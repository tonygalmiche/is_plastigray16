# -*- coding: utf-8 -*-
from odoo import models,fields,api
from odoo.exceptions import ValidationError
import datetime
import time
import psycopg2
import sys
from math import *
import logging
_logger = logging.getLogger(__name__)


class is_liste_servir_client(models.Model):
    _name='is.liste.servir.client'
    _description="Client Liste à servir"
    _order='name'

    name                  = fields.Many2one('res.partner', 'Client')
    liste_servir_id       = fields.Many2one('is.liste.servir', 'Liste à servir')
    is_source_location_id = fields.Many2one('stock.location', 'Emplacement Source', related='name.is_source_location_id', store=True)
    listes_servir         = fields.Text("Listes à servir", compute='_compute_aff_listes_servir', readonly=True, store=False)
    nb_liste_servir       = fields.Integer("Nombre de listes à servir", compute='_compute_nb_liste_servir', readonly=True, store=False)
    zip                   = fields.Char('Code postal')
    city                  = fields.Char('Ville')
    delai_transport = fields.Integer('Délai de transport')
    date_debut      = fields.Date("Date de début d'expédition")
    date_fin        = fields.Date("Date de fin d'expédition")
    livrable        = fields.Boolean("Livrable")

    def _compute_aff_listes_servir(self):
        for obj in self:
            liste_servir_obj = self.env['is.liste.servir']
            liste_servir_ids = liste_servir_obj.search([('partner_id','=',obj.name.id),('state','!=','traite')])
            obj.listes_servir = '\n'.join([liste.name for liste in liste_servir_ids])

    def _compute_nb_liste_servir(self):
        for obj in self:
            liste_servir_obj = self.env['is.liste.servir']
            liste_servir_ids = liste_servir_obj.search([('partner_id','=',obj.name.id),('state','!=','traite')])
            obj.nb_liste_servir = len(liste_servir_ids)

    def creer_liste_servir_action(self):
        for obj in self:
            liste_servir_obj = self.env['is.liste.servir']

            if obj.name.is_source_location_id:
                is_source_location_id=obj.name.is_source_location_id.id
            else:
                is_source_location=liste_servir_obj._get_default_location()
                is_source_location_id=is_source_location.id
            vals={
                'partner_id'           : obj.name.id,
                'transporteur_id'      : obj.name.is_transporteur_id.id,
                'is_source_location_id': is_source_location_id,
                'date_debut'           : obj.date_debut,
                'date_fin'             : obj.date_fin,
                'livrable'             : obj.livrable,
            }
            #** Une liste à servir par BL, selon le découpage du client (demande 2172) **
            # Les lignes de commandes sont regroupées par clé de découpage (commande client, commande Odoo,
            # article, statut AQP, point de déchargement) : une liste à servir est créée pour chaque clé,
            # pour que les UM scannées soient affectées au bon BL
            listes_servir = []
            liste_servir = liste_servir_obj.create(vals)
            rows = liste_servir._get_lignes_commandes()
            decoupage = obj.name.is_decoupage_bl
            groupes = {}
            for row in rows:
                cle = liste_servir_obj._get_cle_decoupage(
                    decoupage, row['is_client_order_ref'], row['order_id'], row['product_id'],
                    row['is_point_dechargement'], row['is_livree_aqp'],
                )
                groupes.setdefault(cle, []).append(row)
            for cle, rows_cle in groupes.items():
                if not liste_servir:
                    liste_servir = liste_servir_obj.create(vals)
                liste_servir._importer_lignes(rows_cle, decoupage)
                if liste_servir.line_ids:
                    listes_servir.append(liste_servir)
                    liste_servir = False
            if liste_servir:
                liste_servir.sudo().unlink()
            #**********************************************************************

            if not listes_servir:
                criteres = "commandes fermes jusqu'au %s"%obj.date_fin.strftime('%d/%m/%Y') if obj.date_fin else "commandes fermes"
                if obj.date_debut:
                    criteres += " à partir du %s"%obj.date_debut.strftime('%d/%m/%Y')
                if obj.livrable:
                    criteres += ", livrables uniquement"
                raise ValidationError("Aucune ligne de commande à livrer pour %s avec ces critères (%s)"%(obj.name.name, criteres))

            if len(listes_servir) > 1:
                return {
                    'name': 'ls',
                    'view_mode': 'tree,form',
                    'view_type': 'form',
                    'res_model': 'is.liste.servir',
                    'domain': [
                        ('partner_id' ,'=',obj.name.id),
                        ('state','!=','traite'),
                    ],
                    'type': 'ir.actions.act_window',
                    'limit': 1000,
                }
            return {
                'name': "Liste à servir",
                'view_mode': 'form',
                'res_model': 'is.liste.servir',
                'type': 'ir.actions.act_window',
                'res_id': listes_servir[0].id,
            }



    def liste_servir_action(self):
        for obj in self:
            if obj.nb_liste_servir == 1:
                liste_servir_obj = self.env['is.liste.servir']
                liste_servir_ids = liste_servir_obj.search([('partner_id','=',obj.name.id),('state','!=','traite')])
                return {
                    'name': 'ls',
                    'view_mode': 'form',
                    'res_model': 'is.liste.servir',
                    'res_id': liste_servir_ids[0].id,
                    'type': 'ir.actions.act_window',
                }
            return {
                'name': 'ls',
                'view_mode': 'tree,form',
                'view_type': 'form',
                'res_model': 'is.liste.servir',
                'domain': [
                    ('partner_id' ,'=',obj.name.id),
                    ('state','!=','traite'),
                ],
                'type': 'ir.actions.act_window',
                'limit': 1000,
            }



class is_liste_servir(models.Model):
    _name='is.liste.servir'
    _description="Liste à servir"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order='id desc'

    def _get_default_location(self):
        company_id = self.env.user.company_id.id
        warehouse_obj = self.env['stock.warehouse']
        warehouse_id = warehouse_obj.search([('company_id','=',company_id)])
        location = warehouse_id.out_type_id and  warehouse_id.out_type_id.default_location_src_id
        return location and location or False


    def _compute_is_certificat_conformite_msg(self):
        for obj in self:
            msg = False
            if obj.partner_id.is_certificat_matiere:
                nb=0
                for line in obj.line_ids:
                    certificat = self.env['is.certificat.conformite'].GetCertificat(obj.partner_id, line.product_id.id)
                    if not certificat:
                        nb+=1
                msg=u"Ne pas oublier de fournir les certificats matières."
                if nb:
                    msg+=u"\nATTENTION : Il manque "+str(nb)+u" certificats !"
            obj.is_certificat_conformite_msg = msg


    def _date_fin(self):
        now = datetime.date.today()                 # Date du jour
        date_fin = now + datetime.timedelta(days=1) # J+1
        return date_fin.strftime('%Y-%m-%d')        # Formatage


    active                 = fields.Boolean('Actif', default=True, tracking=True)
    name                   = fields.Char("N°", readonly=True, tracking=True)
    partner_id             = fields.Many2one('res.partner', 'Client', required=True, tracking=True)
    date_debut             = fields.Date("Date de début d'expédition", tracking=True)
    date_fin               = fields.Date("Date de fin d'expédition", required=True, default=lambda self: self._date_fin(), tracking=True)
    livrable               = fields.Boolean("Livrable", default=False, tracking=True)
    transporteur_id        = fields.Many2one('res.partner', 'Transporteur', tracking=True)
    message                = fields.Text("Message")
    commentaire            = fields.Text("Commentaire", tracking=True)
    state                  = fields.Selection([
            ('creation', u'Création'),
            ('analyse', u'Analyse'),
            ('traite', u'Traité')
        ], u"État", readonly=True, index=True, default="creation", tracking=True)
    order_ids              = fields.One2many('sale.order', 'is_liste_servir_id', 'Commandes générées', readonly=False)
    line_ids               = fields.One2many('is.liste.servir.line', 'liste_servir_id', u"Lignes")
    uc_ids                 = fields.One2many('is.liste.servir.uc', 'liste_servir_id', u"UCs")
    um_ids                 = fields.One2many('is.liste.servir.um', 'liste_servir_id', u"UMs")
    is_source_location_id  = fields.Many2one('stock.location', 'Emplacement Source', default=_get_default_location) 
    poids_brut             = fields.Float('Poids brut', compute='_compute', readonly=True, store=False)
    poids_net              = fields.Float('Poids net' , compute='_compute', readonly=True, store=False)
    info_client            = fields.Text("Information client complèmentaire")
    galia_um_ids           = fields.One2many('is.galia.base.um', 'liste_servir_id', u"UMs scannées", readonly=True)
    uc_non_affectes        = fields.Integer(u"UCs non affectés")
    is_certificat_conformite_msg = fields.Text('Certificat de conformité', compute='_compute_is_certificat_conformite_msg', store=False, readonly=True)
    mixer                  = fields.Boolean('Mixer', default=False)
    saut_page_aqp          = fields.Boolean('Saut de page AQP', default=False)
    is_point_dechargement  = fields.Char('Point de déchargement', tracking=True)
    is_livree_aqp          = fields.Boolean('Pièce livrée en AQP', tracking=True)
    decoupage_bl           = fields.Selection(selection='_get_decoupage_bl_selection', string='Découpage des BL', readonly=True, help="Découpage du client utilisé à la création de la liste à servir")
    commande_client        = fields.Char('Commande client', readonly=True, tracking=True, help="Clé de découpage de la liste à servir (1 BL par commande client)")
    commande_odoo_id       = fields.Many2one('sale.order', 'Commande Odoo', readonly=True, tracking=True, help="Clé de découpage de la liste à servir (1 BL par commande Odoo)")
    product_id             = fields.Many2one('product.product', 'Référence client', readonly=True, tracking=True, help="Clé de découpage de la liste à servir (1 BL par référence client)")
    alerte_obligatoire     = fields.Text("Champs obligatoires", compute='_compute_alerte_obligatoire', store=False, readonly=True)
    alerte_uc              = fields.Text("Alerte UC", compute='_compute_alerte_uc', store=False, readonly=True, help="Demande 2210 : UC à cheval sur 2 commandes")
    nb_uc_ids              = fields.Integer(u"Nb UCs", compute='_compute_nb_uc_um_ids', store=False, readonly=True)
    nb_um_ids              = fields.Integer(u"Nb UMs", compute='_compute_nb_uc_um_ids', store=False, readonly=True)


    @api.depends('galia_um_ids', 'galia_um_ids.uc_ids')
    def _compute_nb_uc_um_ids(self):
        for obj in self:
            obj.nb_um_ids = len(obj.galia_um_ids)
            obj.nb_uc_ids = sum(len(um.uc_ids) for um in obj.galia_um_ids)


    def action_view_uc(self):
        action = self.env['ir.actions.act_window']._for_xml_id('is_plastigray16.is_galia_base_uc_action')
        action['domain'] = [('liste_servir_id', '=', self.id)]
        action['context'] = {}
        return action


    def action_view_um(self):
        action = self.env['ir.actions.act_window']._for_xml_id('is_plastigray16.is_galia_base_um_action')
        action['domain'] = [('liste_servir_id', '=', self.id)]
        action['context'] = {}
        return action


    @api.depends('line_ids')
    def _compute_alerte_obligatoire(self):
        for obj in self:
            alerte=[]
            champ_obligatoire = obj.partner_id.is_champ_obligatoire_id
            if champ_obligatoire:
                field_dict={
                    'num_commande_client'  : 'client_order_ref',
                    'point_dechargement'   : 'point_dechargement',
                    'numero_document'      : 'is_numero_document',
                    'caldel_number'        : 'is_caldel_number',
                    'num_ran'              : 'is_num_ran',
                    'tg_number'            : 'is_tg_number',
                    'code_routage'         : 'is_code_routage',
                    'point_destination'    : 'is_point_destination',
                }
                    #'identifiant_transport': 'is_identifiant_transport',

                ligne=1
                for line in obj.line_ids:
                    for key in field_dict:
                        field_name   = field_dict[key]
                        field_value  = line[field_name]
                        field_string = line._fields[field_name].string
                        if champ_obligatoire[key] and not field_value:
                            msg = "%s : %s : Le champ '%s' est obligatoire pour '%s'"%(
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
                    for line in obj.line_ids:
                        code_pg = line.product_id.is_code
                        if code_pg not in mydict:
                            mydict[code_pg]={}
                        
                        point_destination = line.is_point_destination
                        if point_destination not in mydict[code_pg]:
                            mydict[code_pg][point_destination]=0
                        mydict[code_pg][point_destination]+=1
                    for code_pg in mydict:
                        if len(mydict[code_pg])>1:
                            msg = "Le code %s à %s points de destination différent"%(code_pg,len(mydict[code_pg]))
                            alerte.append(msg)
                #**************************************************************

                # Vérifier si plusieurs is_code pour le même is_ref_client ****
                alerte_ref_pg_unique = obj.get_alerte_ref_pg_unique()
                if alerte_ref_pg_unique:
                    alerte.append(alerte_ref_pg_unique)
                #**************************************************************

                #** Recherche si il y a des UC à ré-imprimer ******************
                if champ_obligatoire.controle_remplacement_etiquette:
                    domain=[
                        ('liste_servir_id','=',obj.id),
                        ('reimprime','=',True),
                        ('etiquette_remplacee_le','=',False),
                    ]
                    ucs=self.env['is.galia.base.uc'].search(domain)
                    if len(ucs)>0:
                        alerte.append("Il y a %s étiquettes UC à ré-imprimer"%len(ucs))
                #**************************************************************

            if len(alerte):
                alerte='\n'.join(alerte)
            else:
                alerte = False
            obj.alerte_obligatoire = alerte


    def get_alerte_ref_pg_unique(self):
        "Vérifier si plusieurs is_code pour le même is_ref_client"
        for obj in self:
            alerte=False
            champ_obligatoire = obj.partner_id.is_champ_obligatoire_id
            if champ_obligatoire and champ_obligatoire.ref_pg_unique:
                ref_client_map = {}
                for line in obj.line_ids:
                    ref_client = getattr(line.product_id, 'is_ref_client', False)
                    is_code = getattr(line.product_id, 'is_code', False)
                    if ref_client:
                        if ref_client not in ref_client_map:
                            ref_client_map[ref_client] = set()
                        ref_client_map[ref_client].add(is_code)
                for ref_client, codes in ref_client_map.items():
                    if len(codes) > 1:
                        alerte = f"ATTENTION : Plusieurs codes articles ({', '.join(codes)}) pour la même référence client '{ref_client}'"
            return alerte


    @api.onchange('mixer')
    def onchange_mixer(self):
        for obj in self:
            for line in obj.line_ids:
                line.mixer = self.mixer


    def tableaux(self):
        t=[True,False]
        return t


    @api.depends('line_ids')
    def _compute(self):
        for obj in self:
            poids_brut = 0
            poids_net  = 0
            for line in obj.line_ids:
                poids_brut = poids_brut + line.quantite * line.product_id.weight
                poids_net  = poids_net  + line.quantite * line.product_id.weight_net
            obj.poids_brut = poids_brut
            obj.poids_net  = poids_net



    @api.onchange('partner_id')
    def onchange_partner_id(self):
        if self.partner_id:
            partner = self.partner_id
            if partner.is_source_location_id:
                self.is_source_location_id = partner.is_source_location_id.id
            if partner.is_transporteur_id:
                self.transporteur_id = partner.is_transporteur_id.id


    def _message(self,partner_id,vals):
        if partner_id:
            message=""
            r=self.env['is.liste.servir.message'].search([['name', '=', partner_id]])
            for l in r:
                if l.message:
                    message=message+l.message+'\n'
            partner=self.env['res.partner'].browse(partner_id)
            if partner.is_certificat_matiere:
                message=message+'JOINDRE CERTIFICAT CONFORMITE \n'
            vals["message"]=message
        return vals


    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if "partner_id" in vals:
                vals=self._message(vals["partner_id"], vals)
            vals['name'] = self.env['ir.sequence'].next_by_code('is.liste.servir')
        res=super().create(vals_list)
        return res


    def write(self, vals):
        #** Archivage d'une liste à servir non traitée : détacher ses UM ********
        # Par sécurité (demande 2172) : une UM rattachée à une liste à servir ne peut pas être scannée sur une
        # autre. Jamais une fois le BL généré (état Traité) : les UM restent sur le BL
        if vals.get('active') is False:
            for obj in self:
                if obj.active and obj.state!='traite':
                    ums = self.env['is.galia.base.um'].sudo().with_context(active_test=False).search([
                        ('liste_servir_id','=',obj.id),
                    ])
                    if ums:
                        ums.write({'liste_servir_id': False})
                        obj.message_post(body="UM détachées à l'archivage : %s"%', '.join(ums.mapped('name')))
        #**********************************************************************
        return super().write(vals)


    @api.onchange('line_ids','partner_id')
    def onchange_line_ids(self):
        self.uc_ids = False
        uc_ids=[]
        for line in self.line_ids:
            if line.mixer==False:
                vals={
                    "uc_id": line.uc_id.id,
                    "nb_uc": line.nb_uc,
                    "um_id": line.um_id.id,
                    "nb_um": line.nb_um,
                }
                uc_ids.append([0,0,vals])
        dict={}
        for line in self.line_ids:
            if line.mixer==True:
                key="%s-%s"%(line.um_id.id,line.uc_id.id)
                if key not in dict:
                    dict[key]={
                        "uc_id": line.uc_id.id,
                        "nb_uc": 0,
                        "um_id": line.um_id.id,
                        "nb_um": 0,
                    }
                dict[key]["nb_uc"]+=line.nb_uc
                dict[key]["nb_um"]+=line.nb_um
        for key in dict:
            vals={
                "uc_id": dict[key]["uc_id"],
                "nb_uc": dict[key]["nb_uc"],
                "um_id": dict[key]["um_id"],
                "nb_um": dict[key]["nb_um"],
            }
            uc_ids.append([0,0,vals])
        self.uc_ids=uc_ids


    @api.onchange('uc_ids','line_ids')
    def onchange_uc_ids(self):
        self.um_ids = False
        um_ids=[]
        for line in self.uc_ids:
            if line.mixer==False:
                vals={
                    "um_id": line.um_id.id,
                    "nb_um": ceil(line.nb_um),
                }
                um_ids.append([0,0,vals])
        dict={}
        for line in self.uc_ids:
            if line.mixer==True:
                key="%s"%(line.uc_id.id)
                if key not in dict:
                    dict[key]={
                        "um_id": line.um_id.id,
                        "nb_um": 0,
                    }
                dict[key]["nb_um"]+=line.nb_um
        for key in dict:
            vals={
                "um_id": dict[key]["um_id"],
                "nb_um": ceil(dict[key]["nb_um"]),
            }
            um_ids.append([0,0,vals])
        self.um_ids=um_ids


    def _get_sql(self,obj):
        SQL="""
            SELECT  sol.order_id,
                    sol.product_id,
                    sol.is_client_order_ref,
                    sol.is_date_livraison,
                    sol.is_date_expedition,
                    sol.product_uom_qty,
                    sol.price_unit,
                    sol.is_justification,
                    sol.is_date_heure_livraison_au_plus_tot,
                    sol.is_numero_document,
                    sol.is_caldel_number,
                    sol.is_tg_number,
                    sol.is_num_ran,
                    sol.is_identifiant_transport,
                    sol.is_code_routage,
                    sol.is_point_destination,
                    so.is_point_dechargement,
                    pt.is_livree_aqp
            FROM sale_order so INNER JOIN sale_order_line sol ON so.id=sol.order_id
                               INNER JOIN product_product pp ON pp.id=sol.product_id
                               INNER JOIN product_template pt ON pp.product_tmpl_id=pt.id
            WHERE so.partner_id="""+str(obj.partner_id.id)+"""
                  AND so.state='draft'
                  AND sol.is_date_expedition<='"""+str(obj.date_fin)+"""'
                  AND sol.product_id>0
                  AND sol.is_type_commande='ferme'
                  AND so.is_type_commande!='ls'
        """
        if obj.date_debut:
            SQL=SQL+" and sol.is_date_expedition>='"+str(obj.date_debut)+"' "
        if obj.partner_id.is_decoupage_bl in ('cde_client', 'statut_aqp_cde_client', 'point_dechargement_cde_client'):
            OrderBy="sol.is_client_order_ref"
        else:
            OrderBy="sol.product_id"
        SQL=SQL+"order by "+OrderBy
        return SQL


    @api.model
    def _get_decoupage_bl_selection(self):
        return self.env['res.partner']._fields['is_decoupage_bl'].selection


    def _get_lignes_commandes(self):
        """Lignes des commandes du client à livrer (date de fin et date de début de la liste à servir)"""
        self.ensure_one()
        self._cr.execute(self._get_sql(self))
        return self._cr.dictfetchall()


    @api.model
    def _get_cle_decoupage(self, decoupage, commande_client, order_id, product_id, point_dechargement, livree_aqp):
        """Clé de découpage d'une ligne : les lignes de même clé vont sur la même liste à servir, donc sur le même BL
        (demande 2172). Champ vide (client créé hors du formulaire) : 1 BL par client à livrer"""
        cle = {}
        if decoupage in ('cde_client', 'statut_aqp_cde_client', 'point_dechargement_cde_client'):
            cle['commande_client'] = commande_client or False
        if decoupage=='cde_odoo':
            cle['commande_odoo_id'] = order_id or False
        if decoupage=='ref_client':
            cle['product_id'] = product_id or False
        if decoupage in ('statut_aqp', 'statut_aqp_cde_client', 'point_dechargement_statut_aqp'):
            cle['is_livree_aqp'] = bool(livree_aqp)
        if decoupage in ('point_dechargement', 'point_dechargement_statut_aqp', 'point_dechargement_cde_client'):
            cle['is_point_dechargement'] = point_dechargement or False
        return tuple(sorted(cle.items()))


    def _importer_lignes(self, rows, decoupage):
        """Création des lignes de la liste à servir à partir des lignes de commandes d'une même clé de découpage"""
        cr = self._cr
        for obj in self:
            #** Clé de découpage de la liste à servir *************************
            cle = {}
            if rows:
                row = rows[0]
                cle = dict(self._get_cle_decoupage(
                    decoupage, row['is_client_order_ref'], row['order_id'], row['product_id'],
                    row['is_point_dechargement'], row['is_livree_aqp'],
                ))
            cle['decoupage_bl'] = decoupage or 'client_a_livrer'
            obj.write(cle)
            point_dechargement = cle.get('is_point_dechargement') or None
            #*******************************************************************

            #** Connexion à Dynacase *******************************************
            if obj.partner_id.is_certificat_matiere:
                uid=self._uid
                user=self.env['res.users'].browse(uid)
                password=user.company_id.is_dynacase_pwd
                cnx=False
                try:
                    cnx = psycopg2.connect("host='dynacase' port=5432 dbname='freedom' user='dynacaseowner' password='"+password+"'")
                    cursor = cnx.cursor()
                except:
                    msg="Impossible de se connecter à Dynacase"
                    _logger.info(msg)
                    cursor=False
            #*******************************************************************

            for row in obj.line_ids:
                row.unlink()
            line_obj = self.env['is.liste.servir.line']
            sequence=0
            for row in rows:
                sequence=sequence+1
                product_id=row['product_id']
                product=self.env['product.product'].browse(product_id)

                #** Recherche du certificat matière ****************************
                certificat_matiere=False
                if obj.partner_id.is_certificat_matiere and cursor:
                    SQL="""
                        select id
                        from doc69106
                        where doctype='F' and locked='0' and cmc_codepg='"""+product.is_code+"""' limit 1
                    """
                    _logger.info(SQL)
                    cursor.execute(SQL)
                    result2 = cursor.fetchall()
                    for row2 in result2:
                        certificat_matiere=row2[0]
                        msg="certificat_matiere=%s"%row2[0]
                        _logger.info(msg)
                #***************************************************************

                stock01 = product.get_stock('f', obj.is_source_location_id.name)
                lots01 = product.get_stock_lot(obj.is_source_location_id.name)
                stocka  = product.get_stock('f')
                stockq  = product.get_stock('t')
                qt=row['product_uom_qty']
                livrable=False
                if qt<=stock01:
                    livrable=True
                test=True
                if obj.livrable==True and livrable==False:
                    test=False
                if test:
                    vals={
                        'liste_servir_id'   : obj.id,
                        'sequence'          : sequence,
                        'order_id'          : row['order_id'],
                        'product_id'        : row['product_id'],
                        'client_order_ref'  : row['is_client_order_ref'],
                        'date_livraison'    : row['is_date_livraison'],
                        'date_expedition'   : row['is_date_expedition'],
                        'prix'              : row['price_unit'],
                        'justification'     : row['is_justification'],
                        'quantite'          : qt,
                        'livrable'          : livrable,
                        'stock01'           : stock01,
                        'lots01'            : lots01,
                        'stocka'            : stocka,
                        'stockq'            : stockq,
                        'certificat_matiere': certificat_matiere,
                        'point_dechargement': point_dechargement,
                        'is_date_heure_livraison_au_plus_tot': row['is_date_heure_livraison_au_plus_tot'],
                        'is_numero_document'                 : row['is_numero_document'],
                        'is_caldel_number'                   : row['is_caldel_number'],
                        'is_tg_number'                       : row['is_tg_number'],
                        'is_num_ran'                         : row['is_num_ran'],
                        'is_identifiant_transport'           : row['is_identifiant_transport'],
                        'is_code_routage'                    : row['is_code_routage'],
                        'is_point_destination'               : row['is_point_destination'],
                    }
                    line_obj.create(vals)
            obj.onchange_line_ids()
            obj.onchange_uc_ids()
            obj.state="analyse"


    def _calculer_livrable_lignes(self, obj):
        """Cumule les besoins par article, met à jour le champ livrable de chaque ligne
        et retourne la liste des articles en stock insuffisant."""
        stock_par_article = {}
        for line in obj.line_ids:
            pid = line.product_id.id
            if pid not in stock_par_article:
                stock_par_article[pid] = {
                    'stock01'  : line.stock01,
                    'quantite' : 0,
                    'code'     : line.product_id.display_name,
                }
            stock_par_article[pid]['quantite'] += line.quantite
        for line in obj.line_ids:
            pid = line.product_id.id
            line.livrable = stock_par_article[pid]['quantite'] <= stock_par_article[pid]['stock01']
        manquants = []
        for pid, data in stock_par_article.items():
            if data['quantite'] > data['stock01']:
                manquants.append(u"  - %s : quantité totale %.0f > stock source disponible %.0f" % (
                    data['code'], data['quantite'], data['stock01']))
        return manquants


    def action_actualiser_stock(self):
        for obj in self:
            for line in obj.line_ids:
                product = line.product_id
                line.stock01 = product.get_stock('f', obj.is_source_location_id.name)
                line.lots01  = product.get_stock_lot(obj.is_source_location_id.name)
                line.stocka  = product.get_stock('f')
                line.stockq  = product.get_stock('t')
            self._calculer_livrable_lignes(obj)


    def action_generer_bl(self):
        cr = self._cr
        for obj in self:
            #** 1 liste à servir = 1 BL (demande 2172) ****************************
            # Blocage si les lignes donneraient plusieurs BL avec le découpage actuel du client
            # (ligne modifiée, découpage du client changé depuis la création de la liste à servir...)
            decoupage = obj.partner_id.is_decoupage_bl
            cles = set()
            for line in obj.line_ids:
                cles.add(self._get_cle_decoupage(
                    decoupage, line.client_order_ref, line.order_id.id, line.product_id.id,
                    line.point_dechargement or line.order_id.is_point_dechargement, line.product_id.is_livree_aqp,
                ))
            if len(cles)>1:
                raise ValidationError(
                    "Cette liste à servir donnerait %s BL avec le découpage du client (%s).\n"
                    "Il faut l'archiver et la recréer depuis le menu 'Clients à livrer'."%(
                        len(cles), dict(obj.partner_id._fields['is_decoupage_bl'].selection).get(decoupage, '1 BL par client à livrer'),
                    )
                )
            #***********************************************************************

            #** Mettre à jour le stock sur les lignes ****************************
            obj.action_actualiser_stock()
            #***********************************************************************

            #** Vérifier que le stock disponible (stock01) est suffisant par article ***
            manquants = self._calculer_livrable_lignes(obj)
            if manquants:
                raise ValidationError(
                    u"Stock insuffisant pour les articles suivants :\n" + u"\n".join(manquants)
                )
            #***********************************************************************

            obj.order_ids.unlink()
            SQL=self._get_sql(obj)
            cr.execute(SQL)
            result = cr.fetchall()
            Test=True
            for line in obj.line_ids:
                key1=str(line.order_id.id)+"-"+str(line.product_id.id)
                anomalie="Commande non trouvée"
                for order in result:
                    key2=str(order[0])+"-"+str(order[1])
                    if key1==key2:
                        anomalie=""
                line.anomalie=anomalie
                if anomalie!="":
                    Test=False

            #** Accèder à la liste des commandes générées **********************
            if Test:
                self.generer_bl(obj)
                obj.state="traite"
                ids=[]
                for order in obj.order_ids:
                    ids.append(order.id)
                res= {
                    'domain': "[('id','in',[" + ','.join(map(str, list(ids))) + "])]",
                    'name': 'Commandes',
                    'view_mode': 'tree,form',
                    'res_model': 'sale.order',
                    'type': 'ir.actions.act_window',
                }
                return res
            #*******************************************************************


    def generer_bl(self,obj):
        cr = self._cr
        uid = self._uid
        ids = self._ids
        context = self._context
        order_obj = self.env['sale.order']
        #** Une seule commande (un seul BL) par liste à servir (demande 2172) *****
        # Le découpage en plusieurs BL est fait à la création des listes à servir (Clients à livrer)
        vals={}
        lines = []
        point_dechargement = obj.is_point_dechargement or False
        for line in obj.line_ids:
            quotation_line={
                "product_id"         : line.product_id.id,
                "sequence"           : 1,
                "product_uom_qty"    : line.quantite,
                "price_unit"         : line.prix,
                "is_justification"   : line.justification,
                "product_uom"        : line.product_id.uom_id.id,
                "is_client_order_ref": line.client_order_ref,
                "is_date_livraison"  : line.date_livraison,
                "is_date_expedition" : line.date_expedition,
                "is_type_commande"   : 'ferme',
                "is_date_heure_livraison_au_plus_tot": line.is_date_heure_livraison_au_plus_tot,
                "is_numero_document"                 : line.is_numero_document,
                "is_caldel_number"                   : line.is_caldel_number,
                "is_tg_number"                       : line.is_tg_number,
                "is_num_ran"                         : line.is_num_ran,
                "is_identifiant_transport"           : line.is_identifiant_transport,
                "is_code_routage"                    : line.is_code_routage,
                "is_point_destination"               : line.is_point_destination,

                #"is_point_dechargement"               : line.point_dechargement,



            }
            if line.point_dechargement:
                point_dechargement = line.point_dechargement
            lines.append([0,False,quotation_line])
            values = {
                'partner_id': obj.partner_id.id,
                'is_source_location_id': obj.is_source_location_id.id,
                'client_order_ref'     : obj.name,
                'is_liste_servir_id'   : obj.id,
                'origin'               : obj.name,
                'order_line'           : lines,
                'picking_policy'       : 'direct',
                #'is_transporteur_id'   : obj.transporteur_id.id,
                'is_type_commande'     : 'ls',
                'is_info_client'       : obj.info_client,
                'is_point_dechargement': point_dechargement,
            }
            vals.update(values)

        if vals:
            new_id = order_obj.create(vals)
            new_id.pg_onchange_partner_id()
            new_id.is_transporteur_id=obj.transporteur_id.id
        #***********************************************************************

        #** Supprimer les lignes des commandes d'origine ***********************
        SQL="""
            select sol.order_id, sol.product_id, sol.product_uom_qty, sol.id
            from sale_order so inner join sale_order_line sol on so.id=sol.order_id
            where so.partner_id="""+str(obj.partner_id.id)+""" and so.state='draft' 
                  and sol.is_date_expedition<='"""+str(obj.date_fin)+"""' and sol.product_id>0
        """
        if obj.date_debut:
            SQL=SQL+" and sol.is_date_expedition>='"+str(obj.date_debut)+"' "

        SQL=SQL+" order by sol.is_date_expedition, sol.is_date_livraison"


        cr.execute(SQL)
        result = cr.fetchall()
        for line in obj.line_ids:
            key1=str(line.order_id.id)+"-"+str(line.product_id.id)
            quantite=line.quantite
            for order in result:
                key2=str(order[0])+"-"+str(order[1])
                if key1==key2 and quantite>=0:
                    order_line=self.env['sale.order.line'].search([('id', '=', order[3])])
                    qty=order_line.product_uom_qty
                    if quantite>=qty:
                        order=order_line.order_id
                        order_line.unlink()
                        #** Supprimer la commande si celle-ci est vide *********
                        if len(order.order_line)==0 and order.is_type_commande=='standard':
                            order.unlink()
                        #*******************************************************
                    else:
                        reste=qty-quantite
                        order_line.product_uom_qty = reste
                    quantite=quantite-qty
        #***********************************************************************


    def get_is_code_rowspan(self,product_id):
        cr = self._cr
        for obj in self:
            SQL="""
                select count(*)
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                where 
                    ls.id="""+str(obj.id)+""" and 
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
            SQL="""
                select count(*)
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                where 
                    ls.id="""+str(obj.id)+""" and 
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
            SQL="""
                select 

                    pt.is_code,
                    um.name,
                    uc.num_eti,
                    uc.qt_pieces,
                    pp.id,
                    um.id
                from is_galia_base_uc uc inner join is_galia_base_um um on uc.um_id=um.id
                                         inner join is_liste_servir ls on um.liste_servir_id=ls.id
                                         inner join product_product pp on uc.product_id=pp.id 
                                         inner join product_template pt on pp.product_tmpl_id=pt.id
                where ls.id="""+str(obj.id)+"""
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
                    'is_code_rowspan': is_code_rowspan,
                    'um_rowspan': um_rowspan,
                }
                res.append(vals)
        return res


    def _get_articles_plusieurs_lignes(self):
        """Demande 2210 : articles présents sur plusieurs lignes de la liste à servir, avec leurs lignes et leurs
        UC scannées (dans l'ordre des UM puis par quantité décroissante, comme affecter_uc_aux_lignes_ls_action)"""
        self.ensure_one()
        res = []
        for product in self.line_ids.mapped('product_id'):
            lines = self.line_ids.filtered(lambda l: l.product_id==product)
            if len(lines)<2:
                continue
            ucs = self.env['is.galia.base.uc']
            for um in self.galia_um_ids:
                ucs += um.uc_ids.filtered(lambda uc: uc.product_id==product).sorted(key=lambda uc: uc.qt_pieces, reverse=True)
            res.append((product, lines, ucs))
        return res


    @api.depends('line_ids', 'galia_um_ids')
    def _compute_alerte_uc(self):
        """Demande 2210 : article sur plusieurs lignes, toutes les UC scannées (total des UC = total des lignes)
        et aucune répartition exacte des UC sur les lignes : une UC est à cheval sur 2 commandes"""
        for obj in self:
            alerte = []
            if obj.state=='analyse':
                for product, lines, ucs in obj._get_articles_plusieurs_lignes():
                    if sum(ucs.mapped('qt_pieces'))!=sum(lines.mapped('quantite')):
                        continue
                    if not ucs.repartir_uc([(line, line.quantite) for line in lines]):
                        alerte.append("%s : lignes de %s : aucune répartition exacte des UC (%s) sur les lignes, une UC est à cheval sur 2 commandes : appoint à refaire commande par commande" % (
                            product.is_code,
                            ", ".join(str(int(q)) for q in lines.mapped('quantite')),
                            ", ".join(str(q) for q in sorted(set(ucs.mapped('qt_pieces')))),
                        ))
            obj.alerte_uc = "\n".join(alerte) or False


    def affecter_uc_aux_lignes_ls_action(self):
        # Demande 2210 : affectation calculée en mémoire (même règle qu'avant : UC par quantité décroissante, sans
        # dépasser la quantité de la ligne), puis écriture des seules UC dont la ligne change. Avant, remise à vide
        # de toutes les UC puis une recherche et une écriture par UC (10 à 20 s pour 400 UC)
        for obj in self:
            ucs_ls = self.env['is.galia.base.uc'].search([('liste_servir_id','=',obj.id)])
            affectation = {}  # uc.id -> ligne de liste à servir
            qt_par_ligne = {}  # line.id -> quantité des UC affectées
            for line in obj.line_ids:
                for um in obj.galia_um_ids:
                    if line.product_id==um.product_id:
                        for uc in um.uc_ids.sorted(key=lambda uc: uc.qt_pieces, reverse=True):
                            if uc.id not in affectation:
                                qt = qt_par_ligne.get(line.id, 0)+uc.qt_pieces
                                if qt<=line.quantite:
                                    affectation[uc.id] = line
                                    qt_par_ligne[line.id] = qt

            #** Article sur plusieurs lignes dont une ne tombe pas juste ******
            # => recherche d'une répartition exacte des UC (sinon affectation ci-dessus conservée)
            for product, lines, ucs in obj._get_articles_plusieurs_lignes():
                if all(qt_par_ligne.get(line.id, 0)==line.quantite for line in lines):
                    continue
                repartition = ucs.repartir_uc([(line, line.quantite) for line in lines])
                if repartition:
                    affectation.update(repartition)
            #******************************************************************

            #** Écriture des seules UC modifiées ******************************
            ucs_ls |= self.env['is.galia.base.uc'].browse(list(affectation))
            nb = 0
            for uc in ucs_ls:
                line = affectation.get(uc.id, self.env['is.liste.servir.line'])
                if uc.ls_line_id!=line:
                    uc.ls_line_id = line.id
                if not line:
                    nb+=1
            obj.uc_non_affectes = nb
            #******************************************************************


class is_liste_servir_line(models.Model):
    _name='is.liste.servir.line'
    _description="Lignes liste à servir"
    _order='sequence,id'

    def name_get(self):
        res=[]
        for obj in self:
            t=[]
            t.append(obj.product_id.is_code)
            if obj.client_order_ref:
                t.append(obj.client_order_ref)
            if obj.point_dechargement:
                t.append(obj.point_dechargement)
            name=u", ".join(t)
            res.append((obj.id, name))
        return res


    def name_search(self, cr, user, name='', args=None, operator='ilike', context=None, limit=100):
        if not args:
            args = []
        if name:
            ids = self.search(cr, user, ['|','|',('product_id.is_code','ilike', name),('client_order_ref','ilike', name),('point_dechargement','ilike', name)], limit=limit, context=context)
        else:
            ids = self.search(cr, user, args, limit=limit, context=context)
        result = self.name_get(cr, user, ids, context=context)
        return result


    @api.depends('product_id','quantite')
    def _compute(self):
        cr = self._cr
        for obj in self:
            if obj.product_id:
                mold_dossierf=False
                if obj.product_id.is_dossierf_id:
                    mold_dossierf=obj.product_id.is_dossierf_id.name
                if obj.product_id.is_mold_id:
                    mold_dossierf=obj.product_id.is_mold_id.name
                obj.mold_dossierf=mold_dossierf

                SQL="""
                    select pa.ul,pa.qty,pa.ul_container,pa.rows*pa.ul_qty
                    from product_product pp left outer join product_packaging pa on pp.id=pa.product_id 
                    where pp.id="""+str(obj.product_id.id)+"""
                    limit 1
                """
                cr.execute(SQL)
                result = cr.fetchall()
                for row in result:
                    if row[0]:
                        qt=obj.quantite
                        stock01_uc = obj.stock01
                        stocka_uc  = obj.stocka
                        stockq_uc  = obj.stockq
                        uc=row[1]
                        if uc!=0:
                            nb_uc=qt/uc
                            stock01_uc = stock01_uc/uc
                            stocka_uc  = stocka_uc/uc
                            stockq_uc  = stockq_uc/uc
                        nb_um=row[3]
                        if row[1]!=0 and row[3]!=0:
                            nb_um=qt/(row[1]*row[3])
                        obj.uc_id     = row[0]
                        obj.nb_uc     = nb_uc
                        obj.um_id     = row[2]
                        obj.nb_um     = nb_um
                        obj.stock01_uc = stock01_uc
                        obj.stocka_uc  = stocka_uc
                        obj.stockq_uc  = stockq_uc

    def _compute_is_certificat_conformite_vsb(self):
        for obj in self:
            vsb = False
            if obj.liste_servir_id.partner_id.is_certificat_matiere:
                certificat = self.env['is.certificat.conformite'].GetCertificat(obj.liste_servir_id.partner_id, obj.product_id.id)
                if certificat:
                    vsb = 1
                else:
                    vsb = 2
            obj.is_certificat_conformite_vsb = vsb


    liste_servir_id    = fields.Many2one('is.liste.servir', 'Liste à servir', required=True, ondelete='cascade')
    sequence           = fields.Integer('Sequence')
    product_id         = fields.Many2one('product.product', 'Article', required=True, readonly=True)

    mold_id            = fields.Many2one('is.mold', 'Moule'          , related='product_id.is_mold_id', readonly=True)
    dossierf_id        = fields.Many2one('is.dossierf', 'Dossier F'  , related='product_id.is_dossierf_id', readonly=True)
    mold_dossierf      = fields.Char('Moule / Dossier F', compute='_compute', readonly=True, store=True)

    stock01            = fields.Float('Stock Source US', readonly=True , help="Stock 01 en US")
    lots01             = fields.Text('Lots Source US'  , readonly=True)
    stocka             = fields.Float('Stock A US' , readonly=True  , help="Stock A en US")
    stockq             = fields.Float('Stock Q US' , readonly=True  , help="Stock Q en US")

    stock01_uc         = fields.Float('Stock 01 UC' , help="Stock Source en UC", compute='_compute', readonly=True, store=True)
    stocka_uc          = fields.Float('Stock A UC'  , help="Stock A en UC" , compute='_compute', readonly=True, store=True)
    stockq_uc          = fields.Float('Stock Q UC'  , help="Stock Q en UC" , compute='_compute', readonly=True, store=True)

    date_livraison     = fields.Date('Date de livraison', readonly=True)
    quantite           = fields.Float('Qt Cde US')
    livrable           = fields.Boolean("Livrable")
    date_expedition    = fields.Date("Date d'expédition"   , readonly=True)
    prix               = fields.Float("Prix", digits=(14,4), readonly=True)
    justification      = fields.Char('Justification')
    uc_id              = fields.Many2one('is.product.ul', 'UC'      , compute='_compute', readonly=True, store=True)
    nb_uc              = fields.Float('Qt Cde UC'                    , compute='_compute', readonly=True, store=True)
    um_id              = fields.Many2one('is.product.ul', 'UM'      , compute='_compute', readonly=True, store=True)
    nb_um              = fields.Float('Qt Cde UM'                    , compute='_compute', readonly=True, store=True)
    mixer              = fields.Boolean('Mixer', help="L'UM de cet article peut-être mixée avec un autre", default=False)
    order_id           = fields.Many2one('sale.order', 'Commande', required=False, readonly=True)
    client_order_ref   = fields.Char('Cde Client', readonly=True)
    point_dechargement = fields.Char('Point de déchargement')
    certificat_matiere = fields.Char('Certificat matiere', readonly=True)
    anomalie           = fields.Char('Commentaire')
    is_certificat_conformite_vsb = fields.Integer('Certificat de conformité', compute='_compute_is_certificat_conformite_vsb', store=False, readonly=True)

    is_date_heure_livraison_au_plus_tot = fields.Char('Liv au plus tôt'  , help="Champ 'DateHeurelivraisonAuPlusTot' pour EDI Weidplas")
    is_numero_document                  = fields.Char('N°Document'       , help="Champ 'NumeroDocument' pour EDI Weidplas => N°UM de PSA")
    is_caldel_number                    = fields.Char('Caldel Number'    , help="Champ 'CaldelNumber' pour EDI Weidplas")
    is_tg_number                        = fields.Char('TG Number'        , help="Champ 'TGNumber' pour EDI Weidplas => N°UM de Weidplas")
    is_num_ran                          = fields.Char('NumRAN'           , help="Champ 'NumRAN' pour EDI PO => N°UM de PO")
    is_code_routage                     = fields.Char('Code routage'     , help="Champ 'CodeRoutage' pour EDI Weidplas")
    is_point_destination                = fields.Char('Point destination', help="Champ 'CodeIdentificationPointDestination' pour EDI Weidplas")
    is_identifiant_transport            = fields.Char("N° identifiant transport", help="Champ 'IdTransport' pour EDI Weidplas/PO à remettre sur le BL")


    def pas_de_certifcat_action(self):
        for obj in self:
            print(obj)


    def imprimer_certificat_action(self):
        view_id = self.env.ref('is_plastigray16.is_certificat_conformite_form_view').id
        for obj in self:
            certificat = self.env['is.certificat.conformite'].GetCertificat(obj.liste_servir_id.partner_id, obj.product_id.id)
            if certificat:
                return {
                    'name': "Certificat de conformité",
                    'view_mode': 'form',
                    'view_id': view_id,
                    'res_model': 'is.certificat.conformite',
                    'type': 'ir.actions.act_window',
                    'res_id': certificat.id,
                    'domain': '[]',
                }


    def action_acceder_certificat(self):
        context=self._context
        if 'certificat_matiere' in context:
            docid=context['certificat_matiere']
            return {
                'name': "Certificat",
                'url': "https://dynacase-rp/?sole=Y&app=FDL&action=FDL_CARD&id="+docid,
                'type': 'ir.actions.act_url',
            }


    def action_acceder_article(self):
        view_id = self.env.ref('is_plastigray16.is_product_template_only_form_view').id
        for obj in self:
            return {
                'name': "Article",
                'view_mode': 'form',
                'view_id': view_id,
                'res_model': 'product.template',
                'type': 'ir.actions.act_window',
                'res_id': obj.product_id.product_tmpl_id.id,
                'domain': '[]',
            }



class is_liste_servir_message(models.Model):
    _name='is.liste.servir.message'
    _description="Message liste à servir"
    _order='name'
    _sql_constraints = [('name_uniq','UNIQUE(name)', 'Ce client existe déjà')] 

    name    = fields.Many2one('res.partner', 'Client', required=True)
    message = fields.Text('Message')


class is_liste_servir_uc(models.Model):
    _name='is.liste.servir.uc'
    _description="UC Liste à servir"
    _order='uc_id'

    liste_servir_id = fields.Many2one('is.liste.servir', 'Liste à servir', required=True, ondelete='cascade')
    uc_id           = fields.Many2one('is.product.ul', 'UC')
    nb_uc           = fields.Float('Nb UC')
    um_id           = fields.Many2one('is.product.ul', 'UM')
    nb_um           = fields.Float('Nb UM')
    mixer           = fields.Boolean('Mixer', help="L'UM peut-être mixée avec une autre", default=False)

 
class is_liste_servir_um(models.Model):
    _name='is.liste.servir.um'
    _description="UM Liste à servir"
    _order='um_id,nb_um desc'

    liste_servir_id = fields.Many2one('is.liste.servir', 'Liste à servir', required=True, ondelete='cascade')
    um_id           = fields.Many2one('is.product.ul', 'UM')
    nb_um           = fields.Float('Nb UM')





