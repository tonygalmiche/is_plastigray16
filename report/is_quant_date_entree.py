# -*- coding: utf-8 -*-
from odoo import models, fields, tools
import logging
_logger = logging.getLogger(__name__)


class is_quant_date_entree(models.Model):
    """Demande 2209 : quants dont la date d'entrée est postérieure de plus d'un jour à la date de création du lot"""
    _name        = 'is.quant.date.entree'
    _description = "Dates d'entrée à corriger"
    _order       = 'ecart desc, product_id, location_id'
    _auto        = False

    quant_id     = fields.Many2one('stock.quant', 'Quant')
    product_id   = fields.Many2one('product.product', 'Article')
    location_id  = fields.Many2one('stock.location', 'Emplacement')
    lot_id       = fields.Many2one('stock.lot', 'Lot')
    quantite     = fields.Float('Quantité', digits=(16, 6))
    date_entree  = fields.Datetime("Date d'entrée")
    date_lot     = fields.Datetime("Création du lot")
    ecart        = fields.Float("Écart (jours)", digits=(16, 1))


    def remettre_date_creation_lot_action(self):
        for obj in self:
            if obj.quant_id and obj.lot_id.create_date:
                obj.quant_id.sudo().write({'in_date': obj.lot_id.create_date})
        return {'type': 'ir.actions.client', 'tag': 'reload'}


    def init(self):
        tools.drop_view_if_exists(self._cr, 'is_quant_date_entree')
        self._cr.execute("""
            CREATE OR REPLACE VIEW is_quant_date_entree AS (
                SELECT
                    sq.id                   id,
                    sq.id                   quant_id,
                    sq.product_id           product_id,
                    sq.location_id          location_id,
                    sq.lot_id               lot_id,
                    sq.quantity             quantite,
                    sq.in_date              date_entree,
                    lot.create_date         date_lot,
                    round((extract(epoch from (sq.in_date - lot.create_date))/86400)::numeric, 1) ecart
                FROM stock_quant sq JOIN stock_location sl ON sq.location_id=sl.id
                                    JOIN stock_lot     lot ON sq.lot_id=lot.id
                WHERE
                    sl.usage='internal' AND
                    sq.quantity>0 AND
                    sq.in_date > lot.create_date + interval '1 day'
            )
        """)
