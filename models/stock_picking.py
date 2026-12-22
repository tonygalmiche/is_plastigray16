# -*- coding: utf-8 -*-
from odoo import models,fields,api,tools,SUPERUSER_ID  # type: ignore
from odoo.exceptions import ValidationError            # type: ignore
from markupsafe import Markup
from datetime import datetime, date, timedelta
from subprocess import PIPE, Popen
import string
import time
import re
import logging
import base64
_logger = logging.getLogger(__name__)


class stock_picking_type(models.Model):
    _inherit = "stock.picking.type"


    def name_get(self):
        res = []
        for picking_type in self:
            name = picking_type.name
            res.append((picking_type.id, name))
        return res


class is_stock_picking_colisage(models.Model):
    _name='is.stock.picking.colisage'
    _description="UC du picking"
    _order='colis_id'

    picking_id = fields.Many2one('stock.picking', 'Picking', required=True, ondelete='cascade')
    colis_id   = fields.Many2one('is.product.ul', 'Colis')
    nb         = fields.Float('Nb')



class is_stock_picking_pdf(models.Model):
    _name = 'is.stock.picking.pdf'
    _description = u'BL PDF'
    _order='id desc'

    picking_id        = fields.Many2one('stock.picking', 'Picking', required=True, ondelete="cascade")
    bl_pdf_ids        = fields.Many2many('ir.attachment', 'is_stock_picking_pdf_rel', 'pdf_id', 'attachment_id', 'BL PDF')




class stock_picking(models.Model):
    _inherit = "stock.picking"
    _order   = "date desc, name desc"
    
    is_sale_order_id       = fields.Many2one('sale.order', 'Commande Client (champ obsolète dans Odoo 16 car remplacé par sale_id)')
    is_purchase_order_id   = fields.Many2one('purchase.order', 'Commande Fournisseur', tracking=True)
    is_transporteur_id     = fields.Many2one('res.partner', 'Transporteur', compute='_compute_transporteur_dates', store=True, readonly=False, tracking=True)
    is_date_expedition     = fields.Date("Date d'expédition"            , compute='_compute_transporteur_dates', store=True, readonly=False, tracking=True)
    is_date_livraison      = fields.Date("Date d'arrivée chez le client", compute='_compute_transporteur_dates', store=True, readonly=False, tracking=True)
    is_date_livraison_vsb  = fields.Boolean('Avertissement VSB', store=False, compute='_compute_is_date_livraison_vsb', readonly=True)
    is_date_livraison_msg  = fields.Char("Avertissement"       , store=False, compute='_compute_is_date_livraison_vsb', readonly=True)
    is_num_bl              = fields.Char("N° BL fournisseur", copy=False, tracking=True)
    is_date_reception      = fields.Date('Date de réception', tracking=True)
    is_facture_pk_id       = fields.Many2one('is.facture.pk', 'Facture PK', tracking=True)
    is_piece_jointe        = fields.Boolean(u"Pièce jointe", store=False, readonly=True, compute='_compute_is_piece_jointe')
    is_galia_um            = fields.Boolean(u"Test si étiquettes scannées sur Liste à servir", store=False, readonly=True, compute='_compute_is_galia_um')
    is_mode_envoi_facture  = fields.Selection(related="partner_id.is_mode_envoi_facture", string="Mode d'envoi des factures")
    is_traitement_edi      = fields.Selection(related='partner_id.is_traitement_edi', string='Traitement EDI', readonly=True)
    is_import_function     = fields.Selection(related='partner_id.is_import_function')
    is_date_imprime_bl     = fields.Datetime("Date impression BL Galia", tracking=True)
    is_date_envoi_bl_mail  = fields.Datetime("Date envoi du BL par mail", tracking=True)
    is_date_traitement_edi = fields.Datetime("Date traitement EDI", tracking=True)
    invoice_state = fields.Selection([
            ('none'      , 'Non applicable'),
            ('2binvoiced', "À facturer"),
            ('invoiced'  , "Facturé"),
        ], "Facturation", default="2binvoiced", compute="_compute_invoice_state", store=True, tracking=True)
    is_point_dechargement = fields.Char('Point de déchargement', compute='compute_is_point_dechargement', store=True, readonly=True, tracking=True)
    is_colisage_ids       = fields.One2many('is.stock.picking.colisage', 'picking_id', "Colisage", readonly=1)
    is_nb_um              = fields.Integer('Nb UM', readonly=1, tracking=True)
    is_nb_uc              = fields.Integer('Nb UC', readonly=1, tracking=True)
    is_alerte             = fields.Text('Alerte', readonly=1, tracking=True)

    is_reception_inter_site_id = fields.Many2one('is.reception.inter.site', 'Réception inter-site', copy=False, tracking=True)
    is_qt_livree_inter_site    = fields.Float("Qt livrée inter-site", digits=(12, 6), copy=False, tracking=True)
    is_qt_reception            = fields.Float("Qt réception", digits=(12, 6), compute='_compute_is_qt_reception', store=False, readonly=True, help="Quantité faite si la réception est faite, sinon quantité prévue")
    is_location_dest_prevu_id  = fields.Many2one('stock.location', 'Emplacement', help="Emplacement de destination du premier mouvement", compute='_compute_is_location_mouvement_id', store=False, readonly=True)

    is_plaque_immatriculation = fields.Char("Plaque d’immatriculation", copy=False, tracking=True)
    is_dossier_transport      = fields.Char("N° de dossier de transport ", copy=False, tracking=True)
    is_identifiant_transport  = fields.Char("N° identifiant transport", copy=False, tracking=True)
    is_votre_contact_id       = fields.Many2one('res.partner', 'Votre contact', readonly=True, tracking=True)
    is_poids_net              = fields.Float("Poids net" , digits=(12, 1), copy=False, tracking=True)
    is_poids_brut             = fields.Float("Poids brut", digits=(12, 1), copy=False, tracking=True)
    is_alerte_obligatoire     = fields.Text("Champs obligatoires", compute='_compute_is_alerte_obligatoire', store=False, readonly=True)
    is_bl_pdf_ids             = fields.One2many('is.stock.picking.pdf', 'picking_id', 'BL PDF')
    is_envoi_bl_mail          = fields.Selection(related='partner_id.is_envoi_bl_mail', readonly=True)
    is_a_scanner              = fields.Boolean("À scanner", compute='_compute_is_a_scanner', store=True, readonly=False, copy=False, tracking=True,
        help="Demande 2208 : cochée, les lots sortis sont ceux des UC scannées sur la liste à servir (validation bloquée si une ligne "
             "n'est pas scannée en totalité ou si le stock du lot est insuffisant) ; décochée, lots sortis en FIFO")


    # Le BL est créé vide puis ses lignes y sont rattachées : calcul au rattachement des lignes, pas dans le create.
    # Une modification à la main est conservée tant que l'emplacement et les articles du BL ne changent pas
    @api.depends('location_id','picking_type_id','move_ids.product_id')
    def _compute_is_a_scanner(self):
        for obj in self:
            if obj.state in ('done','cancel'):
                # BL validé ou annulé : valeur conservée (une méthode de calcul doit affecter chaque enregistrement)
                obj.is_a_scanner = obj.is_a_scanner
                continue
            a_scanner = False
            if obj.company_id.is_destockage_scan_uc and obj.picking_type_id.code=='outgoing' and not obj.location_id.is_stock_client:
                a_scanner = any(move.product_id.is_category_id.a_scanner for move in obj.move_ids)
            obj.is_a_scanner = a_scanner

    @api.depends('move_ids_without_package','is_point_dechargement','is_plaque_immatriculation','is_dossier_transport')
    def _compute_is_alerte_obligatoire(self):
        for obj in self:
            alerte=[]
            champ_obligatoire = obj.partner_id.is_champ_obligatoire_id
            if champ_obligatoire:
                if champ_obligatoire.point_dechargement and not obj.is_point_dechargement:
                   alerte.append("Le champ 'Point de déchargement' est obligatoire")
                if champ_obligatoire.is_plaque_immatriculation and not obj.is_plaque_immatriculation:
                   alerte.append("Le champ 'Plaque d’immatriculation' est obligatoire")
                if champ_obligatoire.is_dossier_transport and not obj.is_dossier_transport:
                   alerte.append("Le champ 'N° de dossier de transport' est obligatoire")

                if champ_obligatoire.identifiant_transport and not obj.is_identifiant_transport:
                   alerte.append("Le champ 'N° identifiant transport' est obligatoire")




                field_dict={
                    'num_commande_client'  : 'is_client_order_ref',
                    'numero_document'      : 'is_numero_document',
                    'caldel_number'        : 'is_caldel_number',
                    'num_ran'              : 'is_num_ran',
                    #'identifiant_transport': 'is_identifiant_transport',
                    'tg_number'            : 'is_tg_number',
                    'code_routage'         : 'is_code_routage',
                    'point_destination'    : 'is_point_destination',
                }
                ligne=1
                for move in obj.move_ids_without_package:
                    if move.sale_line_id:
                        line = move.sale_line_id
                        for key in field_dict:
                            field_name   = field_dict[key]
                            field_value  = line[field_name]
                            field_string = line._fields[field_name].string
                            if champ_obligatoire[key] and not field_value:
                                msg = "%s : %s : Le champ '%s' est obligatoire sur la ligne de commande pour '%s'"%(
                                        str(ligne).ljust(2),
                                        line.product_id.is_code.ljust(7),
                                        field_string,
                                        champ_obligatoire.name,
                                )
                                alerte.append(msg)
                    ligne+=1

                #** Point de destination unique par article *******************
                if champ_obligatoire.point_destination_unique:
                    mydict={}
                    for move in obj.move_ids_without_package:
                        code_pg = move.product_id.is_code
                        if code_pg not in mydict:
                            mydict[code_pg]={}
                        
                        point_destination = move.sale_line_id.is_point_destination
                        if point_destination not in mydict[code_pg]:
                            mydict[code_pg][point_destination]=0
                        mydict[code_pg][point_destination]+=1
                    for code_pg in mydict:
                        if len(mydict[code_pg])>1:
                            msg = "Le code %s à %s points de destination différent sur les lignes de la commande"%(code_pg,len(mydict[code_pg]))
                            alerte.append(msg)
                #**************************************************************


                #** Recherche si il y a des UC à ré-imprimer ******************
                if champ_obligatoire.controle_remplacement_etiquette:
                    if obj.sale_id.is_liste_servir_id:
                        domain=[
                            ('liste_servir_id','=',obj.sale_id.is_liste_servir_id.id),
                            ('reimprime','=',True),
                            ('etiquette_remplacee_le','=',False),
                        ]
                        ucs=self.env['is.galia.base.uc'].search(domain)
                        if len(ucs)>0:
                            alerte.append("Il y a %s étiquettes UC à ré-imprimer"%len(ucs))
                #**************************************************************

            #** Vérifier si des contacts "Envoi bl automatique" existent *****
            if obj.picking_type_id.id == 2 and obj.partner_id.is_envoi_bl_mail == 'depuis_bl':
                contacts_envoi = obj._get_contacts_envoi_bl()
                if not contacts_envoi:
                    alerte.append("⚠️ Aucun contact de type 'Envoi bl automatique' trouvé pour envoyer le BL par mail")
            #*****************************************************************

            if len(alerte):
                alerte='\n'.join(alerte)
            else:
                alerte = False
            obj.is_alerte_obligatoire = alerte


    def write(self, vals):
        if 'is_plaque_immatriculation' in  vals:
            if not bool(re.fullmatch(r'[A-Z0-9]+', vals['is_plaque_immatriculation'])):
                raise ValidationError("La plaque d'immatriculation ne doit contenir que des chiffres et des majuscules\nEnregistrement impossible")
        res=super().write(vals)
        return res
            

    @api.depends('move_ids_without_package')
    def _compute_is_location_mouvement_id(self):
        for obj in self:
            location_id = False
            for line in obj.move_ids_without_package:
                location_id=line.is_location_dest_prevu_id.id
                break
            obj.is_location_dest_prevu_id = location_id


    # move_ids et pas move_ids_without_package, qui n'est pas cherchable (avertissement au démarrage)
    @api.depends('state','move_ids.product_uom_qty','move_ids.quantity_done')
    def _compute_is_qt_reception(self):
        for obj in self:
            moves = obj.move_ids.filtered(lambda m: m.state!='cancel')
            if obj.state=='done':
                obj.is_qt_reception = sum(moves.mapped('quantity_done'))
            else:
                obj.is_qt_reception = sum(moves.mapped('product_uom_qty'))


    def voir_picking_action(self):
        for obj in self:
            #view_id=self.env.ref('is_plastigray16.is_account_view_move_form')
            res= {
                'name': obj.name,
                'view_mode': 'form',
                'res_model': 'stock.picking',
                'res_id': obj.id,
                #'view_id': view_id.id,
                'type': 'ir.actions.act_window',
                #'context': {'default_move_type':'out_invoice', 'move_type':'out_invoice', 'journal_type': 'sale'},
                #'domain': [('move_type','=','out_invoice'),('journal_type','=','sale')],
            }
            return res


    def compute_is_identifiant_transport(self):
        "Recherche du champ sur les lignes de la commande pour le renseigner en entête de BL"
        for obj in self:
            if not obj.is_identifiant_transport:
                for move in obj.move_ids_without_package:
                    if move.sale_line_id.is_identifiant_transport:
                        obj.is_identifiant_transport = move.sale_line_id.is_identifiant_transport
                        break


    def compute_is_colisage_ids(self):
        for obj in self:
            obj.compute_is_identifiant_transport()
            colis={}
            lines=[]
            um_ids=[]
            nb_uc=0
            for move in obj.move_ids_without_package:
                for l in move.is_uc_ids:
                    nb_uc+=1
                    if l.um_id not in um_ids:
                        um_ids.append(l.um_id)
            for move in obj.move_ids_without_package:
                packaging=False
                for l in move.product_id.packaging_ids:
                    packaging = l.ul
                if packaging:
                    for l in move.is_uc_ids:
                        if packaging not in colis:
                            colis[packaging]=0
                        colis[packaging]+=1
            for line in colis:
                vals={
                    'picking_id': obj.id,
                    'colis_id'  : line.id,
                    'nb'        : colis[line],
                }
                lines.append([0,0,vals])
            obj.is_colisage_ids.unlink()
            obj.is_colisage_ids = lines
            obj.is_nb_um = len(um_ids)
            obj.is_nb_uc = nb_uc


    def compute_alerte(self):
        for obj in self:
            alerte=[]
            is_qt_uc = quantity_done = 0
            for move in obj.move_ids_without_package:
                if move.quantity_done!=move.is_qt_uc:
                    alerte.append("%s : La quantité scannée (%s) ne correspond pas à la quantité livrée (%s) !"%(move.product_id.is_code,move.is_qt_uc,move.quantity_done))

            #** Demande 2210 : article sur plusieurs lignes, total des UC juste mais pas ligne par ligne
            # (l'affectation cherche déjà une répartition exacte : il n'y en a pas)
            moves = obj.move_ids_without_package
            for product in moves.mapped('product_id'):
                moves_article = moves.filtered(lambda m: m.product_id==product)
                if len(moves_article)<2:
                    continue
                if any(m.quantity_done!=m.is_qt_uc for m in moves_article) and sum(moves_article.mapped('quantity_done'))==sum(moves_article.mapped('is_qt_uc')):
                    alerte.append("%s : aucune répartition exacte des UC sur les lignes, une UC est à cheval sur 2 commandes !"%(product.is_code))
            #******************************************************************
            if len(alerte):
                alerte='\n'.join(alerte)
            else:
                alerte = False
            obj.is_alerte=alerte


    def is_alerte_action(self):
        print(self)


    @api.depends('sale_id.is_point_dechargement')
    def compute_is_point_dechargement(self):
        for obj in self:
            obj.is_point_dechargement = obj.sale_id.is_point_dechargement
            # x = False
            # for line in obj.move_ids_without_package:
            #     x=line.is_point_dechargement
            #     break
            # obj.is_point_dechargement = x


    @api.depends('state', 'move_ids', 'move_ids.invoice_state')
    def _compute_invoice_state(self):
        for obj in self:
            if obj.state=="cancel":
                invoice_state="none"
            else:
                invoice_state="invoiced"
                for line in obj.move_ids_without_package:
                    if line.invoice_state!="invoiced":
                        invoice_state="2binvoiced"
                        break
            obj.invoice_state = invoice_state


    @api.depends('sale_id', 'partner_id')
    def _compute_transporteur_dates(self):
        date_expedition = time.strftime('%Y-%m-%d')
        for obj in self:
            date_livraison = self.env['res.partner'].get_date_livraison(obj.company_id, obj.partner_id, date_expedition)
            is_transporteur_id=False
            if obj.sale_id:
                is_transporteur_id = obj.sale_id.is_transporteur_id.id
            obj.is_transporteur_id = is_transporteur_id
            obj.is_date_expedition = date_expedition
            obj.is_date_livraison  = date_livraison
            if obj.sale_id.is_source_location_id:
                obj.location_id = obj.sale_id.is_source_location_id.id


    @api.onchange('is_date_expedition')
    def onchange_date_expedition(self):
        date_livraison = self.is_date_expedition
        if self.partner_id and self.company_id:
            date_livraison= self.env['res.partner'].get_date_livraison( self.company_id, self.partner_id, self.is_date_expedition)
        self.is_date_livraison = date_livraison


    def creer_factures_action(self):
        """
        Création des factures depuis les BL :
        - Si is_mode_envoi_facture = 'mail_regroupe_bl' : regroupe les BL d'un même client
        - Sinon : 1 BL = 1 facture (facturer les BL un par un)
        La date de la facture est fixée à la date d'expédition (is_date_expedition).
        Si plusieurs BL sont regroupés sur une même facture, on prend la date de la dernière expédition.
        """
        # Séparer les BL selon le mode d'envoi du client (adresse de facturation)
        pickings_regroupe = self.env['stock.picking']
        pickings_separe = self.env['stock.picking']
        
        for obj in self:
            if obj.sale_id:
                if obj.sale_id.partner_invoice_id.is_mode_envoi_facture == 'mail_regroupe_bl':
                    pickings_regroupe |= obj
                else:
                    pickings_separe |= obj
        
        # Regrouper les BL pour les clients avec mail_regroupe_bl
        if pickings_regroupe:
            sale_orders = self.env['sale.order']
            for picking in pickings_regroupe:
                sale_orders |= picking.sale_id
            if sale_orders:
                invoices = sale_orders._create_invoices()
                # Fixer la date de chaque facture à la date de la dernière livraison rattachée
                for invoice in invoices:
                    invoice_sale_orders = invoice.invoice_line_ids.sale_line_ids.order_id
                    related_pickings = pickings_regroupe.filtered(lambda p: p.sale_id in invoice_sale_orders)
                    dates = [p.is_date_expedition for p in related_pickings if p.is_date_expedition]
                    if dates:
                        invoice.invoice_date = max(dates)
        
        # Facturer un par un pour les autres clients (1 BL = 1 facture)
        if pickings_separe:
            for picking in pickings_separe:
                if picking.sale_id:
                    # Passer le picking en contexte pour ne facturer que ses lignes
                    invoices = picking.sale_id.with_context(picking_ids_to_invoice=[picking.id])._create_invoices()
                    if invoices and picking.is_date_expedition:
                        invoices.invoice_date = picking.is_date_expedition


    def transfert_action(self):
        for obj in self:
            print(obj)


    def pj_action(self):
        for obj in self:
            print(obj)


    def _compute_is_piece_jointe(self):
        for obj in self:
            attachments = self.env['ir.attachment'].search([('res_model','=',self._name),('res_id','=',obj.id)])
            pj=False
            if attachments:
                pj=True
            obj.is_piece_jointe=pj


    @api.depends('is_date_livraison', 'partner_id', 'company_id')
    def _compute_is_date_livraison_vsb(self):
        for obj in self:
            vsb = self.check_date_livraison(obj.is_date_livraison, obj.partner_id.id)
            obj.is_date_livraison_vsb=vsb
            msg=''
            if not vsb:
                msg='La date de livraison tombe pendant la fermeture du client !'
            obj.is_date_livraison_msg=msg


    def _compute_is_galia_um(self):
        for obj in self:
            test=False
            if obj.sale_id.is_liste_servir_id.galia_um_ids:
                test=True
            obj.is_galia_um = test


    def get_is_code_rowspan(self,product_id):
        cr = self._cr
        for obj in self:
            liste_servir = obj.sale_id.is_liste_servir_id
            SQL="""
                select count(*)
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                where 
                    ls.id="""+str(liste_servir.id)+""" and 
                    uc.product_id="""+str(product_id)+""" 
            """
            cr.execute(SQL)
            result = cr.fetchall()
            nb=0
            for row in result:
                nb=row[0]
            return nb


    def get_um_rowspan(self,product_id,um_id):
        cr = self._cr
        for obj in self:
            liste_servir = obj.sale_id.is_liste_servir_id
            SQL="""
                select count(*)
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                where 
                    ls.id="""+str(liste_servir.id)+""" and 
                    uc.product_id="""+str(product_id)+""" and
                    um.id="""+str(um_id)+""" 
            """
            cr.execute(SQL)
            result = cr.fetchall()
            nb=0
            for row in result:
                nb=row[0]
            return nb


    def get_etiquettes(self):
        cr = self._cr
        res=[]
        for obj in self:
            #** Recherche des articles du BL **********************************
            product_ids=[]
            for line in obj.move_ids_without_package:
                if line.state=="done":
                    product_id = line.product_id.id
                    if product_id not in product_ids:
                        product_ids.append(str(product_id))
            product_ids = ",".join(product_ids)
            #******************************************************************

            liste_servir = obj.sale_id.is_liste_servir_id
            SQL="""
                select 
                    pt.is_code,
                    um.name,
                    uc.num_eti,
                    uc.qt_pieces,
                    pp.id,
                    um.id,
                    uc.production
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                                         inner join product_template pt on pp.product_tmpl_id=pt.id
                where 
                    ls.id="""+str(liste_servir.id)+""" and 
                    pp.id in ("""+product_ids+""") 
                order by pt.is_code, um.name, uc.num_eti
            """
            cr.execute(SQL)
            result = cr.fetchall()
            ct_code = 0
            ct_um   = 0
            is_code_rowspan = 0
            um_rowspan = 0
            mem_code = ''
            mem_um   = ''
            for row in result:
                is_code_rowspan=0
                um_rowspan=0
                if row[0]!=mem_code:
                    mem_code=row[0]
                    is_code_rowspan=self.get_is_code_rowspan(row[4])
                    ct_code=0

                is_code_um = (row[0]+row[1])
                if is_code_um!=mem_um:
                    mem_um=is_code_um
                    um_rowspan=self.get_um_rowspan(row[4],row[5])
                    ct_um=0

                ct_code+=1
                ct_um+=1

                vals={
                    'is_code'  : row[0],
                    'um'       : row[1],
                    'uc'       : row[2],
                    'qt_pieces': row[3],
                    'lot'      : row[6],
                    'is_code_rowspan': is_code_rowspan,
                    'um_rowspan': um_rowspan,
                }
                res.append(vals)
        return res


    def check_date_livraison(self, date_livraison,  partner_id, context=None):
        res_partner = self.env['res.partner']
        if partner_id and date_livraison:
            partner = self.env['res.partner'].browse(partner_id)
            # jours de fermeture de la société
            jours_fermes = res_partner.num_closing_days(partner)
            # Jours de congé de la société
            leave_dates = res_partner.get_leave_dates(partner,avec_jours_feries=True)
            # num de jour dans la semaine de la date de livraison
            if type(date_livraison) is str:
                date_livraison = datetime.strptime(date_livraison, '%Y-%m-%d')
            #num_day = time.strftime('%w', time.strptime(date_livraison, '%Y-%m-%d'))
            num_day = date_livraison.strftime('%Y%m%d')
            if int(num_day) in jours_fermes or date_livraison in leave_dates:
                return False
        return True


    def action_imprimer_etiquette_reception(self):
        for obj in self:
            uid=self._uid
            user=self.env['res.users'].browse(uid)
            soc=user.company_id.partner_id.is_code
            return {
                'type' : 'ir.actions.act_url',
                'url': 'http://odoo16/odoo-erp/reception/Impression_Etiquette_Reception.php?Soc='+str(soc)+'&&zzCode='+str(obj.name),
                'target': '_blank',
            }


    def action_annuler_reception(self):
        cr = self._cr
        for obj in self:
            if obj.state!='done':
                raise ValidationError("Cette réception n'est pas à l'état 'Fait' !")

            #** Quantité à recevoir de nouveau ********************************
            # Si la ligne de commande a déjà une réception ouverte (reliquat), la quantité annulée y est ajoutée.
            # Sinon, le picking est copié. Une copie en plus du reliquat mettrait le reste à recevoir de la ligne
            # de commande sur deux réceptions ouvertes, et l'analyse de la réception inter-site n'en prendrait qu'une
            moves = obj.move_ids_without_package
            open_moves = self.env['stock.move'].search([
                ('purchase_line_id', 'in', moves.purchase_line_id.ids),
                ('picking_id'      , '!=', obj.id),
                ('picking_type_id' , '=' , obj.picking_type_id.id),
                ('state'           , 'not in', ('draft', 'done', 'cancel')),
            ])
            moves_a_copier = self.env['stock.move']
            for move in moves:
                open_move = open_moves.filtered(lambda m: move.purchase_line_id and m.purchase_line_id==move.purchase_line_id)[:1]
                if open_move:
                    qty = move.product_uom._compute_quantity(move.product_uom_qty, open_move.product_uom)
                    open_move.product_uom_qty += qty
                    open_move._action_assign()
                    open_move.picking_id.message_post(body="Quantité de %s augmentée de %g (annulation de la réception %s)"%(open_move.product_id.is_code, qty, obj.name))
                else:
                    moves_a_copier |= move
            new_picking = open_moves[:1].picking_id
            if moves_a_copier:
                new_picking=obj.copy()
                # Mouvements déjà ajoutés à une réception ouverte : retirés de la copie
                new_picking.move_ids_without_package.filtered(
                    lambda m: m.purchase_line_id and m.purchase_line_id not in moves_a_copier.purchase_line_id
                ).unlink()
                new_picking.action_confirm()
            #******************************************************************

            #** Recherche si les lignes de cette réception son facturées ******
            for line in obj.move_ids_without_package:
                if line.invoice_state=='invoiced':
                    raise ValidationError('Annulation impossible car la réception est déjà facturée !')
                line.invoice_state="none"
            obj.invoice_state='none'
            #******************************************************************

            #** Création des mouvements inverses pour annuller la rcp *********
            for move in obj.move_ids_without_package:
                vals={
                    "product_id": move.product_id.id,
                    "product_uom": move.product_uom.id,
                    "location_id": move.location_dest_id.id,
                    "location_dest_id": move.location_id.id,
                    "origin": move.origin,
                    "name": move.name,
                    "reference": move.reference,
                    "procure_method": "make_to_stock",
                    "product_uom_qty": move.product_uom_qty,
                    "scrapped": False,
                    "propagate_cancel": True,
                    "additional": False,
                    "picking_id":move.picking_id.id,
                }
                move_retour=self.env['stock.move'].create(vals)
                for line in move.move_line_ids:
                    vals={
                        "move_id": move_retour.id,
                        "product_id": line.product_id.id,
                        "product_uom_id": line.product_uom_id.id,
                        "location_id": move.location_dest_id.id,
                        "location_dest_id": move.location_id.id,
                        "lot_id": line.lot_id.id,
                        "qty_done": line.qty_done,
                        "reference": line.reference,
                    }
                    move_line_retour=self.env['stock.move.line'].create(vals)
                move_retour._action_done()
            # #******************************************************************


            #** Annulation du picking d'origigne et des mouvements **************
            for move in obj.move_ids_without_package:
                move.state="cancel"
            obj.state="cancel"
            #for move in retour.move_ids_without_package:
            #    move.state="cancel"
            #******************************************************************

            return {
                'name': "Réception annullée",
                'view_mode': 'form',
                'res_model': 'stock.picking',
                'type': 'ir.actions.act_window',
                'res_id': new_picking.id,
                'domain': '[]',
            }


    def action_invoice_create(self, cr, uid, ids, journal_id, group=False, type='out_invoice', context=None):
        """
            Permet de fixer la date de la facture à la date de la livraison lors 
            de la création des factures à partir des livraisons
        """
        context = context or {}
        todo = {}
        for picking in self.browse(cr, uid, ids, context=context):
            partner = self._get_partner_to_invoice(cr, uid, picking, dict(context, type=type))
            if group:
                key = partner
            else:
                key = picking.id
            for move in picking.move_lines:
                if move.invoice_state == '2binvoiced':
                    if (move.state != 'cancel') and not move.scrapped:
                        todo.setdefault(key, [])
                        todo[key].append(move)
        invoices = []
        for moves in todo.values():
            date_inv=False
            for move in moves:
                date_inv=move.picking_id.is_date_expedition
            context['date_inv']=date_inv
            invoices += self._invoice_create_line(cr, uid, moves, journal_id, type, context=context)
        return invoices


    def affectation_uc_aux_lignes_des_livraisons(self):
        """Après avoir scanné les UC pour la liste à servir, il faut répartir 
        les UC sur les lignes des livraisons pour traiter les cas ou il y a 
        plusieurs lignes pour un même article"""

        cr = self._cr
        for obj in self:
            liste_servir_id = obj.sale_id.is_liste_servir_id.id
            if liste_servir_id:
                moves = obj.move_ids_without_package.sorted(key=lambda l: (l.quantity_done), reverse=False)
                if moves and obj.state!='done':
                    raise ValidationError("Cette réception n'est pas à l'état 'Fait' !")

                #** Demande 2210 : pas de nouveau calcul si l'affectation est déjà juste
                # (réimpression d'un ancien BL : affectation et corrections manuelles conservées)
                ucs_affectees = self.env['is.galia.base.uc'].sudo().with_context(active_test=False).search([
                    ('stock_move_id','in',moves.ids),
                ])
                qt_par_move = {}
                for uc in ucs_affectees:
                    qt_par_move[uc.stock_move_id.id] = qt_par_move.get(uc.stock_move_id.id, 0)+uc.qt_pieces
                if moves and all(qt_par_move.get(move.id, 0)==move.product_uom_qty for move in moves):
                    continue
                #**************************************************************

                #** Calcul de l'affectation des lignes de livraisons aux UC ***
                # Calculée en mémoire puis écrite par l'ORM (et non plus par une remise à vide en SQL suivie d'une
                # réaffectation) : seules les UC dont la ligne de livraison change sont écrites, et le changement
                # apparaît dans le chatter
                affectation = {}  # uc.id -> move
                for move in moves:
                    quantite = move.product_uom_qty
                    filtre=[
                        ('liste_servir_id','=',liste_servir_id)
                    ]
                    if obj.state!='done':
                        raise ValidationError("Cette réception n'est pas à l'état 'Fait' !")
                    # UM et UC archivées comprises (demande 2210) : sinon, à la réimpression d'un BL dont des UM ou
                    # des UC ont été archivées après la livraison (ex : UC archivée comme doublon), leurs UC étaient
                    # vidées par l'écriture ci-dessous. um.uc_ids reprend le contexte active_test=False des UM
                    ums=self.env['is.galia.base.um'].with_context(active_test=False).search(filtre)
                    test=True
                    for um in ums:
                        ucs = um.uc_ids.sorted(key=lambda l: (l.qt_pieces), reverse=False)
                        for uc in ucs:
                            if uc.product_id==move.product_id and uc.id not in affectation and test:
                                affectation[uc.id] = move
                                quantite=quantite-uc.qt_pieces
                                if quantite<=0:
                                    test=False
                #**************************************************************

                #** Demande 2210 : article sur plusieurs lignes dont une ne tombe pas juste
                # => recherche d'une répartition exacte des UC (sinon affectation ci-dessus conservée)
                ucs_parcourues = False  # UC dans l'ordre de parcours de l'affectation ci-dessus, lues seulement si écart
                qt_par_move = {}
                for uc in self.env['is.galia.base.uc'].browse(list(affectation)):
                    move = affectation[uc.id]
                    qt_par_move[move.id] = qt_par_move.get(move.id, 0)+uc.qt_pieces
                for product in moves.mapped('product_id'):
                    moves_article = moves.filtered(lambda m: m.product_id==product)
                    if len(moves_article)<2:
                        continue
                    if all(qt_par_move.get(move.id, 0)==move.product_uom_qty for move in moves_article):
                        continue
                    if ucs_parcourues is False:
                        ucs_parcourues = self.env['is.galia.base.uc']
                        for um in self.env['is.galia.base.um'].with_context(active_test=False).search([('liste_servir_id','=',liste_servir_id)]):
                            ucs_parcourues += um.uc_ids.sorted(key=lambda l: (l.qt_pieces), reverse=False)
                    ucs_article = ucs_parcourues.filtered(lambda uc: uc.product_id==product)
                    repartition = ucs_article.repartir_uc([(move, move.product_uom_qty) for move in moves_article])
                    if repartition:
                        for uc in ucs_article:
                            affectation.pop(uc.id, None)
                        affectation.update(repartition)
                #**************************************************************

                #** Écriture des seules UC modifiées **************************
                # Toutes les UC des UM de la liste à servir, archivées comprises (comme l'ancien UPDATE SQL).
                # En sudo car seuls les groupes 'ADV - Expéditions' et administrateur peuvent écrire sur les UC, alors
                # que cette méthode est appelée à l'impression du BL et à l'envoi du DESADV (l'ancien UPDATE SQL
                # contournait les droits). L'auteur dans le chatter reste l'utilisateur
                ucs = self.env['is.galia.base.uc'].sudo().with_context(active_test=False).search([
                    ('um_id.liste_servir_id','=',liste_servir_id),
                ])
                for uc in ucs:
                    move = affectation.get(uc.id, self.env['stock.move'])
                    if uc.stock_move_id!=move:
                        uc.stock_move_id = move.id
                #**************************************************************
        cr.commit()



    def get_lines_bl_galia(self):
        lines=[]
        res={}
        for obj in self:
            for move in obj.move_ids_without_package:
                nb2=nb3=0
                unite2=unite3=''
                for l in move.product_id.packaging_ids:
                    nb2    = l.qty
                    unite2 = l.ul.name
                key='%s-%s-%s'%(move.product_id.is_code,move.sale_line_id.is_client_order_ref,unite2)
                if key not in res:
                    res[key]={
                        'qt1'    : 0,
                        'qt2'    : 0,
                        'rowspan': 0,
                    }
                res[key]['rowspan']+=1
                res[key]['qt1']+=move.product_uom_qty
                res[key]['qt2']+=move.product_uom_qty/(nb2 or 1)
                vals={
                    'key'                      : key,
                    'is_code_fabrication'      : move.product_id.is_code_fabrication,
                    'is_code'                  : move.product_id.is_code,
                    'designation'              : move.product_id.name,
                    'is_nomenclature_douaniere': move.product_id.is_nomenclature_douaniere,
                    'product_uom'              : move.product_uom.name,
                    'pays'                     : move.product_id.is_origine_produit_id.code,
                    'is_client_order_ref'      : move.sale_line_id.is_client_order_ref,
                    'is_ref_client'            : move.product_id.is_ref_client,
                    'is_ind_plan'              : move.product_id.is_ind_plan,
                    'qt1'                      : 0,
                    'qt2'                      : 0,
                    'rowspan'                  : 0,
                    'is_uc'                    : Markup((move.is_uc or '').replace('\n','<br />')),
                    'is_uc_galia'              : Markup((move.is_uc_galia or '').replace('\n','<br />')),
                    'nb2'                      : nb2,
                    'unite2'                   : unite2,
                    'is_numero_document'       : move.sale_line_id.is_numero_document,
                    'is_caldel_number'         : move.sale_line_id.is_caldel_number,
                    'is_num_ran'               : move.sale_line_id.is_num_ran,
                    'is_um_galia'              :Markup((move.is_um_galia or '').replace('\n','<br />')),  
                    'lig'                      : 0,                       
                }
                lines.append(vals)
        lines2=[]
        for key in res:
            lig=0
            for line in lines:
                if line['key']==key:
                    lig+=1
                    line.update({
                        'qt1'     : "{:,.2f}".format(res[key]['qt1']).replace(","," ").replace(".",","),
                        'qt2'     : "{:,.1f}".format(res[key]['qt2']).replace(","," ").replace(".",","),
                        'rowspan' : res[key]['rowspan'],
                        'lig'     : lig,
                    })
                    lines2.append(line) 
        return lines2


    def compute_poids_net_brut(self):
        for obj in self:
            poids_net = poids_brut = 0
            for move in obj.move_ids_without_package:
                poids_brut += move.product_uom_qty * move.product_id.weight                                        
                poids_net  += move.product_uom_qty * move.product_id.weight_net                                        
            # Arrondi à la précision des champs (digits=(12, 1)) : sinon 44.400000000000006
            # diffère de 44.4 en base et le suivi crée un message à chaque recalcul
            obj.is_poids_brut = round(poids_brut, 1)
            obj.is_poids_net  = round(poids_net, 1)


    def mise_a_jour_colisage_action(self):
        for obj in self:
            obj.compute_poids_net_brut()

            #** Recherche du contact de Plastigray ****************************
            company = self.env.user.company_id
            for contact in company.partner_id.child_ids:
                if contact.is_type_contact.name=='Logistique':
                    obj.is_votre_contact_id = contact.id
                    break
            #******************************************************************

            obj.affectation_uc_aux_lignes_des_livraisons()
            liste_servir_id=obj.sale_id.is_liste_servir_id.id
            if liste_servir_id:
                obj.compute_is_colisage_ids()
            for move in obj.move_ids_without_package:
                move.compute_is_uc_galia()
                move._compute_lots()
            obj.compute_alerte()
            obj.compute_is_point_dechargement()


    def desadv_action(self):
        for obj in self : 
            if obj.is_date_traitement_edi:
                raise ValidationError("Ce DESADV a déjà été envoyé")
            now = datetime.now()
            obj.is_date_traitement_edi = now
            obj.mise_a_jour_colisage_action() # Modif du 06/05/2025

            # traitement_edi=[
            #     ('DESADV'         , 'DESADV (Fusion Gray et ST-Brice)'),
            #     ('DESADV_GRAY'    , 'DESADV Gray'),
            #     ('DESADV_ST_BRICE', 'DESADV ST-Brice'),
            # ]


            # Modif du 28/11/2025 pour unifier à terme les EDI de Gray et ST-Brice
            #name='edi-tenor-desadv-odoo16'
            name=obj.is_traitement_edi
            cdes = self.env['is.commande.externe'].search([('name','=',name)])
            
            if (len(cdes)==0):
                raise ValidationError("Commande externe '%s' non trouvée"%name)
            
            for cde in cdes:
                model=self._name
                uid=self._uid
                user=self.env['res.users'].browse(uid)
                soc=user.company_id.partner_id.is_code
                x = cde.commande
                x = x.replace("#soc"   , soc)
                x = x.replace("#model" , model)
                x = x.replace("#res_id", str(obj.id))
                x = x.replace("#uid"   , str(uid))
                _logger.info(x)

                #Mise à jour de la base de données avant déffectuer la commande externe
                cr=self._cr
                cr.commit()

                p = Popen(x, shell=True, stdout=PIPE, stderr=PIPE)
                stdout, stderr = p.communicate()
                _logger.info("cde:%s, stdout:%s, stderr:%s"%(x,stdout.decode("utf-8"),stderr.decode("utf-8")))
                if stderr:
                    raise ValidationError("%s\n%s"%(x,stderr.decode("utf-8")))
                lines = stdout.decode("utf-8").split('\n')
                body = u"<b>DESADV envoyé</b><br>"+"<br>".join(lines)
                vals={
                    'author_id' : user.partner_id.id,
                    'subtype_id': self.env.ref('mail.mt_comment').id,
                    'body'      : body,
                    'model'     : model,
                    'res_id'    : obj.id
                }
                res=self.env['mail.message'].create(vals)


    def button_validate(self):
        a_scanner = self.filtered(lambda p: p.picking_type_id.code=='outgoing' and p.is_a_scanner)
        a_scanner.affecter_lots_uc()
        (self-a_scanner).action_assign()
        res=super().button_validate()
        #** Demande 2208 : trace du mode de déstockage (chatter et journal Odoo) **
        for obj in self.filtered(lambda p: p.picking_type_id.code=='outgoing' and p.state=='done'):
            mode = "selon les UC scannées" if obj.is_a_scanner else "en FIFO"
            lots = ["%s lot %s (%s)"%(ml.product_id.is_code, ml.lot_id.name or 'sans lot', ml.qty_done) for ml in obj.move_line_ids]
            _logger.info("BL %s : déstockage %s : %s"%(obj.name, mode, ", ".join(lots)))
            obj.message_post(body=Markup("Déstockage %s :<ul>%s</ul>")%(mode, Markup('').join(Markup('<li>%s</li>')%l for l in lots)))
        #**********************************************************************
        return True


    def _trace_erreur_destockage(self, msg):
        """Demande 2208 : erreur de validation dans le chatter du BL et dans le journal Odoo. Message écrit par un curseur à part,
        car l'erreur annule la transaction en cours"""
        self.ensure_one()
        _logger.warning(msg.replace("\n", " | "))
        try:
            with self.env.registry.cursor() as cr:
                # Pas d'attente si le BL est verrouillé par la transaction en cours : la trace est alors seulement dans le journal
                cr.execute("SET LOCAL lock_timeout = '5s'")
                env = api.Environment(cr, self.env.uid, self.env.context)
                env['stock.picking'].browse(self.id).message_post(body=Markup("<br/>").join(msg.split("\n")))
        except Exception as e:
            _logger.warning("BL %s : erreur non écrite dans le chatter (%s)"%(self.name, e))


    def affecter_lots_uc(self):
        """Demande 2208 : lignes de mouvement du BL créées avec les lots des UC scannées sur la liste à servir, et non en FIFO.
        Bloque si une ligne n'est pas scannée en totalité ou si le stock d'un lot est insuffisant dans l'emplacement du BL"""
        for obj in self:
            fin_msg = "\n\nScanner les UC manquantes, faire des BL séparés, ou décocher « À scanner » sur le BL pour le valider en FIFO"
            liste_servir = obj.sale_id.is_liste_servir_id
            if not liste_servir:
                msg = "BL %s « À scanner » : validation impossible car il n'est pas issu d'une liste à servir%s"%(obj.name, fin_msg)
                obj._trace_erreur_destockage(msg)
                raise ValidationError(msg)
            moves = obj.move_ids_without_package.filtered(lambda m: m.state not in ('done','cancel'))

            #** Quantités par article et par lot des UC scannées ***************
            erreurs = []
            lots_uc = {}  # product -> {lot: quantité}
            ucs = self.env['is.galia.base.uc'].search([('um_id.liste_servir_id','=',liste_servir.id)], order='id')
            for uc in ucs:
                for lot, qt in uc.get_lots():
                    if not lot:
                        erreurs.append("%s : lot %s de l'UC %s non trouvé"%(uc.product_id.is_code, uc.production or '', uc.num_eti))
                        continue
                    lots = lots_uc.setdefault(uc.product_id, {})
                    lots[lot] = lots.get(lot, 0)+qt
            #******************************************************************

            #** Contrôle : quantité scannée = quantité du BL, par article *****
            qt_bl = {}
            for move in moves:
                qt_bl[move.product_id] = qt_bl.get(move.product_id, 0)+move.product_uom_qty
            for product in qt_bl.keys() | lots_uc.keys():
                qt_uc = sum(lots_uc.get(product, {}).values())
                if abs(qt_bl.get(product, 0)-qt_uc)>0.0001:
                    erreurs.append("%s : Qt BL=%s, Qt UC scannées=%s"%(product.is_code, qt_bl.get(product, 0), qt_uc))
            #******************************************************************

            #** Contrôle : stock des lots dans l'emplacement du BL ************
            for product, lots in lots_uc.items():
                for lot, qt in lots.items():
                    domain = [
                        ('product_id' ,'=', product.id),
                        ('location_id','=', obj.location_id.id),
                        ('lot_id'     ,'=', lot.id),
                    ]
                    stock = sum(self.env['stock.quant'].search(domain).mapped('quantity'))
                    if stock<qt:
                        erreurs.append("%s : stock insuffisant dans l'emplacement %s pour le lot %s : Stock=%s < Qt UC=%s"%(product.is_code, obj.location_id.name, lot.name, stock, qt))
            #******************************************************************

            if erreurs:
                msg = "BL %s « À scanner » : validation impossible\n\n%s%s"%(obj.name, "\n".join(erreurs), fin_msg)
                obj._trace_erreur_destockage(msg)
                raise ValidationError(msg)

            #** Lignes de mouvement avec les lots des UC **********************
            # Article sur plusieurs lignes : lots répartis sur les lignes dans l'ordre
            for product, lots in lots_uc.items():
                reste_lots = list(lots.items())
                for move in moves.filtered(lambda m: m.product_id==product):
                    move.move_line_ids.unlink()
                    reste = move.product_uom_qty
                    while reste>0.0001 and reste_lots:
                        lot, qt_lot = reste_lots[0]
                        qt = min(reste, qt_lot)
                        self.env['stock.move.line'].create({
                            "move_id"         : move.id,
                            "picking_id"      : obj.id,
                            "product_id"      : product.id,
                            "product_uom_id"  : move.product_uom.id,
                            "location_id"     : move.location_id.id,
                            "location_dest_id": move.location_dest_id.id,
                            "lot_id"          : lot.id,
                            "qty_done"        : qt,
                        })
                        reste -= qt
                        if qt_lot-qt>0.0001:
                            reste_lots[0] = (lot, qt_lot-qt)
                        else:
                            reste_lots.pop(0)
            #******************************************************************


    def action_assign(self):
        for obj in self : 
            if obj.picking_type_id.code=='outgoing':
                for move in obj.move_ids_without_package:
                    move.move_line_ids.unlink()
                    move.quantity_done = move.product_uom_qty


    def test_action(self):
        for obj in self:
            for move in obj.move_ids_without_package:
                move.move_line_ids.unlink()
            obj.action_assign()


    def get_um_ids(self):
        for obj in self:
            ids=[]
            for move in obj.move_ids_without_package:
                for uc in move.is_uc_ids:
                    um_id = uc.um_id.id
                    if um_id not in ids:
                        ids.append(um_id)
            return ids


    def liste_des_um_action(self):
        for obj in self:
            ids=obj.get_um_ids()
            res= {
                'name': obj.name,
                'view_mode': 'tree,form',
                'res_model': 'is.galia.base.um',
                'type': 'ir.actions.act_window',
                'domain': [('id','in',ids)],
            }
            return res


    def get_uc_ids(self):
        for obj in self:
            ids=[]
            for move in obj.move_ids_without_package:
                for uc in move.is_uc_ids:
                    ids.append(uc.id)
            return ids


    def liste_des_uc_action(self):
        for obj in self:
            ids=obj.get_uc_ids()
            res= {
                'name': obj.name,
                'view_mode': 'tree,form',
                'res_model': 'is.galia.base.uc',
                'type': 'ir.actions.act_window',
                'domain': [('id','in',ids)],
            }
            return res


    def imprimer_um_action(self):
        for obj in self:
            ums=[]
            for move in obj.move_ids_without_package:
                for uc in move.is_uc_ids:
                    um = uc.um_id
                    if um not in ums:
                        ums.append(um)
            for um in ums:
                um.imprimer_etiquette_um_action()


    def imprimer_uc_action(self):
        for obj in self:
            for move in obj.move_ids_without_package:
                for uc in move.is_uc_ids:
                    uc.imprimer_etiquette_uc_action()


    def sauvegarde_pdf(self, filename='_BL_Galia.pdf', enregistrer_onglet_bl_pdf=True):
        """Prépare le BL, génère le PDF et l'enregistre. Retourne l'attachment
        Si enregistrer_onglet_bl_pdf=False, le PDF n'est pas ajouté à l'onglet 'BL PDF' du BL"""
        attachment = None
        for obj in self:
            # Préparer le BL
            obj.mise_a_jour_colisage_action()
            obj.compute_is_identifiant_transport()
            if enregistrer_onglet_bl_pdf:
                obj.is_date_imprime_bl = datetime.now()
            if obj.state=='done':
                ums = self.env['is.galia.base.um'].browse(obj.get_um_ids())
                if ums:
                    ums.actualiser_emplacement_um_action()

        # Générer le PDF
        pdf_data = self.env['ir.actions.report']._render_qweb_pdf('is_plastigray16.bl_galia_actions_report', self.ids)[0]

        # Enregistrer le PDF
        for obj in self:
            attachment_obj = self.env['ir.attachment']
            if enregistrer_onglet_bl_pdf:
                # Créer un enregistrement dans is_stock_picking_pdf
                vals = {'picking_id': obj.id}
                pdf_record = self.env['is.stock.picking.pdf'].create(vals)

                # Créer la pièce jointe liée à cet enregistrement
                vals = {
                    'name':        obj.name + filename,
                    'type':        'binary',
                    'res_model':   'is.stock.picking.pdf',
                    'res_id':      pdf_record.id,
                    'datas':       base64.b64encode(pdf_data),
                }
                attachment = attachment_obj.create(vals)
                pdf_record.bl_pdf_ids = [attachment.id]
            else:
                # Pièce jointe non liée à l'onglet 'BL PDF' du BL
                vals = {
                    'name':        obj.name + filename,
                    'type':        'binary',
                    'res_model':   'stock.picking',
                    'res_id':      obj.id,
                    'datas':       base64.b64encode(pdf_data),
                }
                attachment = attachment_obj.create(vals)
        return attachment

    def _get_contacts_envoi_bl(self):
        """Recherche les contacts de type 'Envoi bl automatique' du client"""
        contacts = []
        for obj in self:
            if obj.partner_id:
                # Rechercher les contacts de type "Envoi bl automatique"
                domain = [
                    ('parent_id', '=', obj.partner_id.id),
                    ('is_type_contact.name', '=', 'Envoi bl automatique'),
                    ('email', '!=', False),
                ]
                contacts = self.env['res.partner'].search(domain)
        return contacts

    def envoyer_bl_par_mail_action(self):
        """Envoie le BL par mail si is_envoi_bl_mail = 'depuis_bl'
        Sur la base de test, Postfix redirige les mails externes vers le service "discard"
        (transport_maps) : le mail apparaît "sent" dans les logs mais n'est jamais réellement délivré."""
        for obj in self:
            # Vérifier que le client a activé l'envoi du BL par mail "Depuis le BL"
            if not obj.partner_id.is_envoi_bl_mail or obj.partner_id.is_envoi_bl_mail != 'depuis_bl':
                raise ValidationError("L'envoi du BL par mail n'est pas activé pour ce client ou n'est pas configuré en 'Depuis le BL'")
            
            # Rechercher les contacts destinataires
            contacts_envoi = obj._get_contacts_envoi_bl()
            
            if not contacts_envoi:
                raise ValidationError("Aucun contact de type 'Envoi bl automatique' n'a été trouvé pour envoyer le BL par mail")
            
            # Préparer, générer et sauvegarder le PDF
            attachment = obj.sauvegarde_pdf()

            # Récupérer les pièces jointes ajoutées dans le chatter (hors PDF du BL)
            chatter_attachments = self.env['ir.attachment'].search([
                ('res_model', '=', 'stock.picking'),
                ('res_id', '=', obj.id),
                ('id', '!=', attachment.id),
            ])
            attachment_command_ids = [(4, attachment.id)] + [(4, att.id) for att in chatter_attachments]

            # Construire le corps du mail
            emails = [contact.email for contact in contacts_envoi if contact.email]
            email_body = f"""
            <p>Bonjour,</p>
            <p>Veuillez trouvez ci-joint le bon de livraison <b>{obj.name}</b> en départ du  <b>{obj.is_date_expedition.strftime('%d/%m/%Y') if obj.is_date_expedition else ''}</b>.</p>
            <p>Cordialement,<br/>
            Plastigray</p>
            """

            # Envoyer le mail
            # Ne pas renseigner 'model'/'res_id' : mail.mail hérite de mail.message par délégation,
            # ce qui posterait automatiquement un 2e message (avec les PJ) dans le chatter du BL,
            # en plus du message personnalisé créé ci-dessous.
            user = self.env.user
            mail_values = {
                'subject': f'Bon de livraison {obj.name}',
                'body_html': email_body,
                'email_to': ','.join(emails),
                'email_cc': user.email if user.email else '',
                'state': 'outgoing',
                'attachment_ids': attachment_command_ids,
            }
            
            mail = self.env['mail.mail'].create(mail_values)
            mail.send()
            
            # Ajouter un message au chat avec le PDF
            message_body = f"""
            <p><b>BL envoyé par mail</b></p>
            <p>Le BL <b>{obj.name}</b> a été envoyé à :</p>
            <ul>
            """
            for contact in contacts_envoi:
                message_body += f"<li>{contact.name} ({contact.email})</li>"
            message_body += """
            </ul>
            """
            
            vals = {
                'author_id': user.partner_id.id,
                'subtype_id': self.env.ref('mail.mt_comment').id,
                'body': message_body,
                'model': 'stock.picking',
                'res_id': obj.id,
                'attachment_ids': attachment_command_ids,
            }
            self.env['mail.message'].create(vals)
            
            # Enregistrer la date d'envoi du BL par mail
            obj.is_date_envoi_bl_mail = datetime.now()

    def imprimer_bl_galia_action(self):
        """Génère et enregistre le PDF du BL Galia puis retourne l'action de rapport"""
        self.sauvegarde_pdf()

        # Retourner l'action de rapport
        report_ref = self.env.ref('is_plastigray16.bl_galia_actions_report')
        return report_ref.report_action(self)

    def imprimer_bl_galia_liste_action(self):
        """Génère le PDF du BL Galia pour chaque BL sélectionné (sans l'enregistrer dans l'onglet 'BL PDF'),
        puis retourne le PDF de tous les BL concaténés en téléchargement"""
        attachment = self.sauvegarde_pdf(enregistrer_onglet_bl_pdf=False)
        if attachment:
            return {
                'type': 'ir.actions.act_url',
                'url': '/web/content/%s?download=true' % (attachment.id),
            }

