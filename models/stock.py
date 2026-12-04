# -*- coding: utf-8 -*-
from odoo import models,fields,api,tools,SUPERUSER_ID
from odoo.exceptions import ValidationError
import string
import time
from datetime import datetime, date, timedelta
from subprocess import PIPE, Popen
import logging
_logger = logging.getLogger(__name__)


class stock_location(models.Model):
    _inherit = 'stock.location'

    control_quality = fields.Boolean(u'Contrôle qualité', default=False)
    is_stock_client = fields.Boolean('Stock client (consignation)', default=False, help="Stock en consignation chez le client : les UM des bons de transfert vers cet emplacement passent directement dans l'emplacement Client et cet emplacement est exclu des comparatifs stock / UC")
    is_exclu_inventaire_individuel = fields.Boolean("Exclu de l'inventaire individuel", default=False, help="Emplacement ignoré par l'inventaire d'une référence par scan (ex : ATELIER, 03) : son stock est considéré comme juste et n'est pas modifié. Une UM enregistrée dans cet emplacement doit être déplacée avant d'être scannée ailleurs")
    is_reintegration_um = fields.Boolean("Réintégration des UM en production", default=False, help="Les UM de cet emplacement (ex : PI, C2I) peuvent être réintégrées en production : UM et stock déplacés vers ATELIER, puis UM complétée par le premier scan d'UC du même article sur une presse")

    def name_get(self):
        res = []
        for obj in self:
            name = obj.name
            res.append((obj.id,name))
        return res


class is_commentaire_mouvement_stock(models.Model):
    _name = 'is.commentaire.mouvement.stock'
    _description = 'Comentaires sur les mouvements'

    name = fields.Char('Description', required=True)


class stock_lot(models.Model):
    _inherit = "stock.lot"
    _order="id desc"

    is_date_peremption = fields.Date("Date de péremption")
    is_lot_fournisseur = fields.Char("Lot fournisseur")
    company_id = fields.Many2one('res.company', 'Company', required=True, store=True, index=True, default=1) #J'ai ajouté default=1, sinon, impossible de créer des lots


    # TODO : Cela n'a pas fonctionné
    # def _auto_init(self):
    #     # L'extension 'pg_trgm' (Trigrammes) est indispensable car les index standards (B-Tree) 
    #     # sont incapables de gérer les recherches floues commençant par un joker (ex: '%43445%'). 
    #     # Elle découpe le texte en blocs de 3 lettres pour indexer l'intérieur même des chaînes.

    #     # 1. Initialisation des extensions et passage de unaccent en IMMUTABLE
    #     self._cr.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm;")
    #     self._cr.execute("CREATE EXTENSION IF NOT EXISTS unaccent;")
    #     self._cr.execute("ALTER FUNCTION unaccent(text) IMMUTABLE;")

    #     # 2. On nettoie les anciens essais
    #     self._cr.execute("DROP INDEX IF EXISTS idx_stock_lot_name_gin_exact;")
        
    #     # 3. On s'assure que notre index exact est bien là
    #     self._cr.execute("""
    #         CREATE INDEX IF NOT EXISTS idx_stock_lot_name_gin_exact 
    #         ON stock_lot 
    #         USING gin (unaccent((name)::text) gin_trgm_ops);
    #     """)
        
    #     # 4. L'ASTUCE : On augmente artificiellement le coût du scan séquentiel
    #     # pour forcer Postgres à préférer l'index GIN sur cette petite table
    #     self._cr.execute("ALTER INDEX idx_stock_lot_name_gin_exact SET (fastupdate = off);")

    #     # 5. Laisser Odoo initialiser le modèle standard
    #     res = super(stock_lot, self)._auto_init()

    #     return res




    @api.model_create_multi
    def create(self, vals_list):
        lots = super().create(vals_list)
        # L'UC est scannée sur la presse avant la déclaration de production qui crée le lot : renseigner le lot sur
        # les UC de même Fabrication et même article (en sudo car l'utilisateur n'a pas forcément le droit de modifier les UC)
        for lot in lots:
            ucs = self.env['is.galia.base.uc'].sudo().search([
                ('production', '=', lot.name),
                ('product_id', '=', lot.product_id.id),
                ('lot_id'    , '=', False),
            ])
            ucs.retrouver_lot_action()
        return lots


    def _domain_product_id(self):
        "Modification de la fonction par défaut pour autoriser tous les articles dans un lot"
        domain = [
            #"('tracking', '!=', 'none')",
            "('type', '=', 'product')",
            "'|'",
                "('company_id', '=', False)",
                "('company_id', '=', company_id)"
        ]
        if self.env.context.get('default_product_tmpl_id'):
            domain.insert(0,
                ("('product_tmpl_id', '=', %s)" % self.env.context['default_product_tmpl_id'])
            )
        res='[' + ', '.join(domain) + ']'
        return res


class stock_quant(models.Model):
    _inherit = "stock.quant"
    _order   = "product_id, location_id"

    is_mold_id          = fields.Many2one('is.mold'    , 'Moule'            , related='product_id.is_mold_id'         , readonly=True)


    def _auto_init(self):
        res = super(stock_quant, self)._auto_init()
        
        # 4. Création de l'index composite pour stock_quant
        self._cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_stock_quant_product_location 
            ON stock_quant (product_id, location_id);
        """)
        
        return res


    @api.model
    def _update_available_quantity(self, product_id, location_id, quantity, lot_id=None, package_id=None, owner_id=None, in_date=None):
        """Demande 2209 : la date d'entrée d'un lot n'est jamais postérieure à sa date de création.
        Odoo ignore la date d'un quant à 0 ou négatif et prend la date du jour : un lot remis en stock
        (inventaire, correction manuelle, retour client) perdait sa date et faussait le FIFO"""
        if lot_id and quantity > 0 and location_id.usage == 'internal' and lot_id.create_date:
            in_date = min(in_date, lot_id.create_date) if in_date else lot_id.create_date
        return super()._update_available_quantity(product_id, location_id, quantity, lot_id=lot_id, package_id=package_id, owner_id=owner_id, in_date=in_date)


    @api.onchange('location_id', 'product_id', 'lot_id', 'package_id', 'owner_id')
    def _onchange_location_or_product_id(self):
        vals = {}

        # Once the new line is complete, fetch the new theoretical values.
        if self.product_id and self.location_id:
            # Sanity check if a lot has been set.
            #if self.lot_id:
            #    if self.tracking == 'none' or self.product_id != self.lot_id.product_id:
            #        vals['lot_id'] = None

            quant = self._gather(
                self.product_id, self.location_id, lot_id=self.lot_id,
                package_id=self.package_id, owner_id=self.owner_id, strict=True)
            if quant:
                self.quantity = quant.quantity

            # Special case: directly set the quantity to one for serial numbers,
            # it'll trigger `inventory_quantity` compute.
            if self.lot_id and self.tracking == 'serial':
                vals['inventory_quantity'] = 1
                vals['inventory_quantity_auto_apply'] = 1

        if vals:
            self.update(vals)





