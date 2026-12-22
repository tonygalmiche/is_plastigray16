# -*- coding: utf-8 -*-
import re
from math import *
from odoo import models,fields,api,tools
from odoo.exceptions import ValidationError
from datetime import datetime
import time
import logging
# from .res_partner import societe_comptable_list
_logger = logging.getLogger(__name__)


class is_config_champ(models.Model):
    _name='is.config.champ'
    _description="Configuration champs fiche article"
    _order='name'

    name                = fields.Many2one('is.product.segment', 'Segment à paramètrer', required=False)
    afficher_onglet_cas = fields.Boolean("Afficher l'onglet 'Code CAS'", default=False)
    champs_line         = fields.One2many('is.config.champ.line', 'segment_id', 'Champs')

    _sql_constraints = [
        ('name_uniq'       , 'unique(name)'       , u"Ce formulaire existe déja !"),
    ]

    def copy(self,vals):
        for obj in self:
            vals.update({
                'name' : False,
            })
            res=super(is_config_champ, self).copy(vals)
            for item in obj.champs_line:
                v = {
                    'segment_id': res.id,
                    'name'      : item.name.id,
                    'vsb'       : item.vsb,
                }
                id = self.env['is.config.champ.line'].create(v)
            return res


class is_config_champ_line(models.Model):
    _name='is.config.champ.line'
    _description="Configuration champs fiche article - Lignes"
    _order='segment_id,name'

    segment_id = fields.Many2one('is.config.champ', 'Segment à paramètrer')
    name     = fields.Many2one('ir.model.fields', 'Champ', domain=[
            ('model_id.model', '=','product.template' ),
            ('name', 'like', '_vsb'),
            ('field_description', '!=', 'Champ technique'),
        ]
    )

    vsb      = fields.Boolean('Visible', default=False)


class is_product_ul(models.Model):
    _name='is.product.ul'
    _description="Unité logistique"
    _order='name'
    _sql_constraints = [] 

    name    = fields.Char("Nom",required=True, index=True)
    type    = fields.Selection([('unit','Unité'),('pack','Colis'),('box', 'Box'), ('pallet', 'Palette')], 'Type', required=True)
    height  = fields.Float('Hauteur', help='The height of the package')
    width   = fields.Float('Largeur', help='The width of the package')
    length  = fields.Float('Longueur', help='The length of the package')
    weight  = fields.Float("Poids d'un colis à vide")


class product_packaging(models.Model):
    _inherit = 'product.packaging'

    name         = fields.Char("Conditionnement",required=False)
    product_id   = fields.Many2one('product.product', string='Product', check_company=True, index=True)
    qty          = fields.Integer('Quantité par colis')
    rows         = fields.Integer('Nombre de couches')
    ul           = fields.Many2one('is.product.ul', 'Unité logistique colis')
    ul_container = fields.Many2one('is.product.ul', 'Unité logistique palette')
    ul_qty       = fields.Integer('Colis par couche')



class is_category(models.Model):
    _name='is.category'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description="Catégorie article"
    _order='name'    #Ordre de tri par defaut des listes
    _sql_constraints = [('name_uniq','UNIQUE(name)', 'Ce code existe déjà')] 
    name         = fields.Char("Code",size=40,required=True, index=True, tracking=True)
    active       = fields.Boolean('Actif', default=True, tracking=True)
    commentaire  = fields.Char('Intitulé', tracking=True)
    fantome      = fields.Boolean('Article fantôme', tracking=True, \
        help="Si cette case est cochée, les articles de cette catégorie passeront en fantôme dans les composants de la nomenclature")
    calcul_cout  = fields.Boolean('Calculer le coût', default=True, tracking=True, \
        help="Si cette case est cochée, le coût sera calculé pour les articles de cette catégorie")
    a_inventorier = fields.Boolean(u'Articles à inventorier', tracking=True, \
        help="Si cette case est cochée, les articles de cette catégorie seront inventoriés",default=True)
    limiter_designation_35 = fields.Boolean('Limiter la désignation à 35 caractères', default=True, tracking=True, \
        help="Si cette case est cochée, la désignation des articles de cette catégorie sera limitée à 35 caractères")
    a_scanner = fields.Boolean('À scanner', tracking=True, \
        help="Demande 2208 : articles livrés avec leurs UC scannées. Un BL avec un article de cette catégorie est coché « À scanner » "
             "(si la case de la fiche société est cochée)")

    def _calcul_cout(self):
        cats=self.search([('calcul_cout', '=', True)])
        res=[]
        for cat in cats:
            res.append(cat.id)
        return res


class is_gestionnaire(models.Model):
    _name='is.gestionnaire'
    _description="Gestionnaire article"
    _order='name'
    _sql_constraints = [('name_uniq','UNIQUE(name)', 'Ce code existe déjà')] 

    name        = fields.Char("Code",size=40,required=True, index=True)
    actif       = fields.Boolean('Actif', default=True)
    commentaire = fields.Text('Commentaire')


class is_section_analytique(models.Model):
    _name = 'is.section.analytique'
    _description = 'Section analytique'
    name = fields.Char('Section analytique', required=True)


class is_budget_responsable(models.Model):
    _name = 'is.budget.responsable'
    _description="Responsable budget"
    name = fields.Char('Responsable budget', required=True)


class is_budget_nature(models.Model):
    _name = 'is.budget.nature'
    _description="Nature budget"
    name = fields.Char('Nature budget', required=True)


class is_product_segment(models.Model):
    _name = 'is.product.segment'
    _description = 'Segment article'
    name         = fields.Char('Code', size=256, required=True)
    description  = fields.Text('Commentaire')
    family_line  = fields.One2many('is.product.famille', 'segment_id', 'Familles')
    creation_dossier_article = fields.Boolean('Création dossier article', default=False)


class is_product_famille(models.Model):
    _name = 'is.product.famille'
    _description = 'Famille article'
    name            = fields.Char('Code', size=256, required=True)
    segment_id      = fields.Many2one('is.product.segment', 'Segment', required=True)
    description     = fields.Text('Commentaire')
    sub_family_line = fields.One2many('is.product.sous.famille', 'family_id', 'Sous Familles')


class is_product_sous_famille(models.Model):
    _name = 'is.product.sous.famille'
    _description = 'Sous famille article'
    name        = fields.Char('Code', size=256, required=True)
    family_id   = fields.Many2one('is.product.famille', 'Famille', required=True)
    description = fields.Text('Commentaire')


class is_emb_emplacement(models.Model):
    _name = 'is.emb.emplacement'
    _description="Emplacement"
    name  = fields.Char('Emplacement', required=True)


class is_emb_norme(models.Model):
    _name = 'is.emb.norme'
    _description="Norme"
    name  = fields.Char('Nomenclature/Norme', required=True)


class is_product_client(models.Model):
    _name='is.product.client'
    _description="Article client"
    _order='product_id'

    product_id         = fields.Many2one('product.template', 'Article', required=True, ondelete='cascade')
    client_id          = fields.Many2one('res.partner', 'Client', domain=[('customer','=',True),('is_company','=',True)], required=True)
    client_defaut      = fields.Boolean('Client par défaut', default=True)
    lot_livraison      = fields.Float('Lot de livraison')
    multiple_livraison = fields.Float('Multiple de livraison')


class is_type_etiquette(models.Model):
    _name='is.type.etiquette'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description="Type étiquette"
    _order='name'

    active           = fields.Boolean('Actif', default=True, tracking=True)
    name             = fields.Char("Type d'étiquette"     , required=True, tracking=True)
    code_fournisseur = fields.Char('Code Fournisseur'     , required=True, tracking=True)
    adresse          = fields.Char('Adresse'              , required=True, tracking=True)
    format_etiquette = fields.Selection([ 
        ('DD','DD'),
        ('EC','EC'),
        ('MGI','MGI'),
        ('PG','PG'),
        ('RE','RE'),
        ('VS','VS'),
    ], "Format de l'étiquette", required=True, tracking=True)
    is_cde_rtge_fond_noir = fields.Boolean("Zone 'CDE RTGE' sur fond noir", default=False, tracking=True)


class is_type_etiquette_um(models.Model):
    _name='is.type.etiquette.um'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description="Type étiquette UM"
    _order='name'

    active            = fields.Boolean('Actif', default=True, tracking=True)
    name              = fields.Char("Type d'étiquette UM"  , required=True, tracking=True)
    adresse_expediteur = fields.Char('Adresse expéditeur'  , tracking=True)
    ref_logistique    = fields.Selection([
        ('ref_pg','Ref PG'),
        ('ref_plan','Ref Plan'),
        ('ref_client','Ref client'),
    ], "Ref logistique", tracking=True)
    produit           = fields.Selection([
        ('avec_code_fabrication','Avec code fabrication'),
        ('sans_code_fabrication','Sans code fabrication'),
    ], "Produit", tracking=True)


class is_code_cas(models.Model):
    _name='is.code.cas'
    _description="Code CAS"
    _order='name'

    @api.constrains('poids_autorise')
    def _check_poids_autorise(self):
        for obj in self:
            if obj.poids_autorise == 0:
                raise ValidationError("% de poids autorisé obligatoire !")

    name           = fields.Char("Nom de la substance",           required=True)
    code_einecs    = fields.Char('Code EINECS (EC Number)',       required=True)
    code_cas       = fields.Char('Substance présente (code CAS)', required=True)
    liste_echa     = fields.Selection([ 
        ('Oui','Oui'),
        ('Non','Non'),
    ], "Liste ECHA", required=True)
    poids_autorise = fields.Float('% de poids autorisé', required=True, default=0.1)
    interdit       = fields.Selection([ 
        ('Oui','Oui'),
        ('Non','Non'),
    ], "Substance réglementée", required=True)


    # def name_search(self, cr, user, name='', args=None, operator='ilike', context=None, limit=100):
    #     if not args:
    #         args = []
    #     if name:
    #         ids = self.search(cr, user, ['|','|',('name','ilike', name),('code_einecs','ilike', name),('code_cas','ilike', name)], limit=limit, context=context)
    #     else:
    #         ids = self.search(cr, user, args, limit=limit, context=context)
    #     result = self.name_get(cr, user, ids, context=context)
    #     return result


    def _name_search(self, name='', args=None, operator='ilike', context=None, limit=100):
        if not args:
            args = []
        if name:
            ids = list(self._search(['|','|',('name','ilike', name),('code_einecs','ilike', name),('code_cas','ilike', name)], limit=limit))
        else:
            ids = list(self._search(args, limit=limit))
        return ids


    def name_get(self):
        res = []
        for obj in self:
            name=obj.code_cas or obj.name or obj.code_einecs
            res.append((obj.id,name))
        return res


class is_product_code_cas(models.Model):
    _name='is.product.code.cas'
    _description="Article code CAS"
    _order='code_cas_id'

    @api.constrains('poids')
    def _check_poids(self):
        for obj in self:
            if obj.poids == 0:
                raise ValidationError("% en poids obligatoire !")

    product_id   = fields.Many2one('product.template', 'Article', required=True, ondelete='cascade', readonly=True)
    code_cas_id  = fields.Many2one('is.code.cas', 'Code CAS', required=True)
    poids        = fields.Float('% en poids de ce code CAS dans cette matière', required=True)






class product_template(models.Model):
    _inherit = 'product.template'
    _order='is_code'
    _sql_constraints = [('is_default_code_uniq','UNIQUE(is_code)', 'Ce code existe déjà')]


    @api.depends('is_mold_id','is_dossierf_id')
    def _compute_is_mold_dossierf(self):
        for obj in self:
            mold_dossierf=False
            if obj.is_dossierf_id:
                mold_dossierf=obj.is_dossierf_id.name
            if obj.is_mold_id:
                mold_dossierf=obj.is_mold_id.name
            obj.is_mold_dossierf=mold_dossierf


    @api.depends('is_client_ids')
    def _compute_is_client_id(self):
        for obj in self:
            client_id=False
            for line in obj.is_client_ids:
                if line.client_defaut:
                    client_id=line.client_id
            obj.is_client_id=client_id


    @api.depends('seller_ids')
    def _compute_is_fournisseur_id(self):
        for obj in self:
            fournisseur_id=False
            for line in obj.seller_ids:
                fournisseur_id=line.partner_id.id
                break
            obj.is_fournisseur_id=fournisseur_id


    @api.depends('segment_id','family_id')
    def _compute(self):
        for obj in self:

            #** Conditionnement (UC) *******************************************
            is_uc = is_uc_qt = is_uc_par_um = False
            if obj.packaging_ids:
                packaging=obj.packaging_ids[0]
                is_uc        = packaging.ul.name
                is_uc_qt     = packaging.qty
                is_uc_par_um = packaging.ul_qty * packaging.rows
            obj.is_uc        = is_uc
            obj.is_uc_qt     = is_uc_qt
            obj.is_uc_par_um = is_uc_par_um
            #*******************************************************************


            if len(obj.segment_id)==0:
                # Si pas de segment => Masquer tous les champs
                for model in self.env['ir.model'].search([['model','=',self._name]]):
                    for champ in model.field_id:
                        if champ.name[-4:]=='_vsb':
                            setattr(obj, champ.name, True)
            else:
                # Si segment => Afficher tous les champs
                for model in self.env['ir.model'].search([['model','=',self._name]]):
                    for champ in model.field_id:
                        if champ.name[-4:]=='_vsb':
                            setattr(obj, champ.name, False)

                # Masquer les champs indiqués
                config_champ=self.env['is.config.champ'].search([['name', '=', obj.segment_id.id]])
                for o in config_champ:
                    for line in o.champs_line:
                        if line.vsb==False and line.name:
                            try:
                                setattr(obj, line.name.name, True)
                            except:
                                continue
                    #** Onglet Code CAS ****************************************
                    if o.afficher_onglet_cas==False:
                        obj.is_code_cas_vsb=True
                    #***********************************************************


            #** Onglet Emballage ***********************************************
            vsb=True
            if obj.family_id.name=='EMBALLAGES':
                vsb=False
            obj.is_emb_vsb=vsb
            #*******************************************************************



    @api.constrains('name', 'is_category_id')
    def _check_designation_length(self):
        for obj in self:
            if obj.is_category_id and obj.is_category_id.limiter_designation_35 and obj.name and len(obj.name) > 35:
                raise ValidationError(
                    "La désignation '%s' dépasse 35 caractères (%s caractères). "
                    "La catégorie '%s' limite la désignation à 35 caractères." % (
                        obj.name, len(obj.name), obj.is_category_id.name
                    )
                )

    #** Ajout du tracking sur les champs par défaut 
    name = fields.Char(tracking=True)



    purchase_ok                   = fields.Boolean('Peut être acheté', index=True, tracking=True)
    is_code                       = fields.Char('Code PG', index=True, required=True, tracking=True)
    segment_id                    = fields.Many2one('is.product.segment', 'Segment', required=True, tracking=True)
    family_id                     = fields.Many2one('is.product.famille', 'Famille', tracking=True)
    sub_family_id                 = fields.Many2one('is.product.sous.famille', 'Sous famille', tracking=True)

    is_category_id                = fields.Many2one('is.category', 'Catégorie', tracking=True)
    is_category_id_vsb            = fields.Boolean('Catégorie vsb', store=False, compute='_compute')

    is_gestionnaire_id            = fields.Many2one('is.gestionnaire', 'Gestionnaire', tracking=True)
    is_gestionnaire_id_vsb        = fields.Boolean('Gestionnaire vsb', store=False, compute='_compute')

    is_mold_id                    = fields.Many2one('is.mold', 'Moule', tracking=True)
    is_mold_id_vsb                = fields.Boolean('Moule vsb', store=False, compute='_compute')

    is_dossierf_id                = fields.Many2one('is.dossierf', 'Dossier F', tracking=True)
    is_dossierf_id_vsb            = fields.Boolean('Dossier F vsb', store=False, compute='_compute')

    is_ref_client                 = fields.Char('Référence client', tracking=True)
    is_ref_client_vsb             = fields.Boolean('Référence client vsb', store=False, compute='_compute')

    is_client_ids                 = fields.One2many('is.product.client', 'product_id', u"Clients")
    is_client_ids_vsb             = fields.Boolean('Clients vsb', store=False, compute='_compute')


    is_ref_plan                   = fields.Char('Référence plan', tracking=True)
    is_ref_plan_vsb               = fields.Boolean('Référence plan vsb', store=False, compute='_compute')

    is_ind_plan                   = fields.Char('Indice plan', tracking=True)
    is_ind_plan_vsb               = fields.Boolean('Indice plan vsb', store=False, compute='_compute')

    is_nomenclature_douaniere     = fields.Char('Nomenclature douanière', tracking=True)
    is_nomenclature_douaniere_vsb = fields.Boolean('Nomenclature douanière vsb', store=False, compute='_compute')

    is_stock_secu                 = fields.Integer('Stock de sécurité', tracking=True)
    is_stock_secu_vsb             = fields.Boolean('Stock de sécurité vsb', store=False, compute='_compute')

    is_soumise_regl               = fields.Selection([('S','S'),('R','R'),('SR','SR'),], "Pièce soumise à réglementation", tracking=True)
    is_soumise_regl_vsb           = fields.Boolean('Pièce soumise à réglementation vsb', store=False, compute='_compute')

    is_livree_aqp                 = fields.Boolean('Pièce livrée en AQP', tracking=True)
    is_livree_aqp_vsb             = fields.Boolean('Pièce livrée en AQP vsb', store=False, compute='_compute')

    is_droite_grauche             = fields.Selection([('D','D'),('G','G')], "Pièce droite/gauche", tracking=True)
    is_droite_grauche_vsb         = fields.Boolean('Pièce droite/gauche vsb', store=False, compute='_compute')

    is_type_etiquette_id          = fields.Many2one('is.type.etiquette', 'Type étiquette GALIA', tracking=True)
    is_type_etiquette_id_vsb      = fields.Boolean('Type étiquette GALIA vsb', store=False, compute='_compute')

    is_type_etiquette_um_id       = fields.Many2one('is.type.etiquette.um', 'Type étiquette UM', tracking=True)
    is_type_etiquette_um_id_vsb   = fields.Boolean('Type étiquette UM vsb', store=False, compute='_compute')

    is_um_egale_uc                = fields.Boolean("UM=UC", tracking=True, help=u"Si l'UM est égale à l'UC, il faut cocher cette case et dans ce cas, l'étiquette UM ne sera pas imprimée")
    is_um_egale_uc_vsb            = fields.Boolean('UM=UC vsb', store=False, compute='_compute')

    is_couleur                    = fields.Char('Couleur / Type matière', tracking=True, help="Mettre la couleur pour les matières et la matière pour les produits fabriqués")
    is_couleur_vsb                = fields.Boolean('Couleur / Type matière vsb', store=False, compute='_compute')

    is_livraison_gefbox           = fields.Boolean('Livraison GEFBOX', tracking=True)
    is_livraison_gefbox_vsb       = fields.Boolean('Livraison GEFBOX vsb', store=False, compute='_compute')

    is_perte                      = fields.Float('% de perte', tracking=True)
    is_perte_vsb                  = fields.Boolean('% de perte vsb', store=False, compute='_compute')

    is_destockage                 = fields.Boolean('Déstockage automatique nomenclature', tracking=True, default=True)
    is_destockage_vsb             = fields.Boolean('Déstockage automatique nomenclature vsb', store=False, compute='_compute')

    is_emplacement_destockage_id     = fields.Many2one('stock.location', u'Emplacement déstockage matières OF', tracking=True, domain=[('usage','=','internal')])
    is_emplacement_destockage_id_vsb = fields.Boolean(u'Emplacement déstockage matières OF vsb', store=False, compute='_compute')

    is_ref_fournisseur            = fields.Char('Référence fournisseur', tracking=True)
    is_ref_fournisseur_vsb        = fields.Boolean('Référence fournisseur vsb', store=False, compute='_compute')
    
    lot_mini                      = fields.Float("Lot d'appro.", tracking=True)
    lot_mini_vsb                  = fields.Boolean("Lot d'appro. vsb", store=False, compute='_compute')

    multiple                      = fields.Float('Multiple de', tracking=True)
    multiple_vsb                  = fields.Boolean('Multiple de vsb', store=False, compute='_compute')

    delai_cq                      = fields.Float('Délai contrôle qualité', default=2, tracking=True)
    delai_cq_vsb                  = fields.Boolean('Délai contrôle qualité vsb', store=False, compute='_compute')

    temps_realisation             = fields.Float('Tps réalisation(s)', digits=(14,4), tracking=True)
    temps_realisation_vsb         = fields.Boolean('Tps réalisation(s) vsb', store=False, compute='_compute')

    is_creation_dossier_article     = fields.Boolean('Création dossier article', default=False, tracking=True)
    is_creation_dossier_article_vsb = fields.Boolean('Création dossier article vsb', store=False, compute='_compute')

    is_origine_produit_id         = fields.Many2one('res.country', 'Origine du produit', tracking=True)
    is_origine_produit_id_vsb     = fields.Boolean('Origine du produit vsb', store=False, compute='_compute')

    is_made_in_id                 = fields.Many2one('res.country', 'Made in', tracking=True)
    is_made_in_id_vsb             = fields.Boolean('Made in vsb', store=False, compute='_compute')

    is_produit_perissable         = fields.Boolean('Produit périssable', tracking=True)
    is_produit_perissable_vsb     = fields.Boolean('Produit périssable vsb', store=False, compute='_compute')

    is_section_analytique_id      = fields.Many2one('is.section.analytique', 'Section analytique de revenus', tracking=True)
    is_section_analytique_id_vsb  = fields.Boolean('Section analytique de revenus vsb', store=False, compute='_compute')

    is_section_analytique_ha_id      = fields.Many2one('is.section.analytique', 'Section analytique de dépenses', tracking=True)
    is_section_analytique_ha_id_vsb  = fields.Boolean('Section analytique de dépenses vsb', store=False, compute='_compute')

    is_facturable                 = fields.Boolean('Article facturable', default=True, tracking=True)
    is_facturable_vsb             = fields.Boolean('Article facturable vsb', store=False, compute='_compute')

    is_budget_responsable_id      = fields.Many2one('is.budget.responsable', 'Responsable budget', tracking=True)
    is_budget_responsable_id_vsb  = fields.Boolean('Responsable budget vsb', store=False, compute='_compute')

    is_budget_nature_id           = fields.Many2one('is.budget.nature'     , 'Nature budget', tracking=True)
    is_budget_nature_id_vsb       = fields.Boolean('Nature budget vsb', store=False, compute='_compute')

    is_budget_fv                  = fields.Selection([('F','Fixe'),('V','Variable')], "Budget Fixe ou Variable", tracking=True)
    is_budget_fv_vsb              = fields.Boolean('Budget Fixe ou Variable vsb', store=False, compute='_compute')

    is_ctrl_rcp                   = fields.Selection([('bloque','Produit bloqué'),('aqp','AQP')], "Contrôle réception", tracking=True)
    is_ctrl_rcp_vsb               = fields.Boolean('Contrôle réception vsb', store=False, compute='_compute')

    volume_vsb                    = fields.Boolean('Volume vsb'    , store=False, compute='_compute')
    weight_vsb                    = fields.Boolean('Poids brut vsb', store=False, compute='_compute')



    weight_net                    = fields.Float('Poids net', digits='Stock Weight', tracking=True)
    weight_net_vsb                = fields.Boolean('Poids net vsb' , store=False, compute='_compute')

    is_location_vsb              = fields.Boolean('Emplacement de stockage vsb', store=False, compute='_compute')
    is_location                  = fields.Char('Emplacement de stockage', tracking=True)

    is_uc                         = fields.Char('UC'      , store=False, compute='_compute')
    is_uc_qt                      = fields.Integer('Qt/UC', store=False, compute='_compute')
    is_uc_par_um                  = fields.Integer('Nb UC/UM', store=False, compute='_compute')

    is_mold_dossierf              = fields.Char('Moule ou Dossier F'                       , store=True, compute='_compute_is_mold_dossierf', tracking=True)
    is_client_id                  = fields.Many2one('res.partner', 'Client par défaut'     , store=True, compute='_compute_is_client_id', tracking=True)
    is_fournisseur_id             = fields.Many2one('res.partner', 'Fournisseur par défaut', store=True, compute='_compute_is_fournisseur_id', tracking=True)

    is_dosmat_ctrl_qual                  = fields.Char('Contrôle qualité'            , tracking=True, readonly=True, help="Donnée provenant du dossier article dans odoo0 et alimenté par un script externe la nuit")
    is_dosmat_caracteristique_specifique = fields.Text('Caractéristiques spécifiques', tracking=True, readonly=True, help="Donnée provenant du dossier article dans odoo0 et alimenté par un script externe la nuit")


    #** Champs pour le livret logistique des emballages ************************
    is_emb_vsb                    = fields.Boolean('Visibilité onglet Emballage vsb', store=False, compute='_compute')
    is_emb_couvercle_id           = fields.Many2one('product.template', u"Couvercle", tracking=True, domain=[('is_code','=like','700%')], help="Renseigné uniquement si l'emballage n'inclus pas déjà le couvercle")
    is_emb_palette_id             = fields.Many2one('product.template', u"Palette"  , tracking=True, domain=[('is_code','=like','720%')], help="Renseigné uniquement si l'emballage n'inclus pas déjà la palette")
    is_emb_cerclage               = fields.Selection([
                                        ('filmage','filmage'),
                                        ('cerclage','cerclage'),
                                        ('filmage+cerclage','filmage+cerclage')
                                    ], "Cerclage/film", tracking=True)
    is_emb_nb_uc_par_um           = fields.Integer('Nb UC/UM.', tracking=True)
    is_gerbage_stockage           = fields.Integer('Gerbage au stockage', tracking=True)
    is_emb_matiere                = fields.Selection([
                                        ('bois'      , 'bois'),
                                        ('carton'    , 'carton'),
                                        ('grille'    , 'grille'),
                                        ('metallique', 'métallique'),
                                        ('plastique' , 'plastique'),
                                    ], "Matière", tracking=True)

    is_emb_emplacement_id         = fields.Many2one('is.emb.emplacement', 'Emplacement de stock', tracking=True)
    is_emb_norme_id               = fields.Many2one('is.emb.norme', 'Nomenclature/Norme', tracking=True)
    is_emb_long_interne           = fields.Float('Longueur interne (mm)', digits=(14,2), tracking=True)
    is_emb_larg_interne           = fields.Float('Largeur interne (mm)' , digits=(14,2), tracking=True)
    is_emb_haut_interne           = fields.Float('Hauteur interne (mm)' , digits=(14,2), tracking=True)
    is_emb_long_externe           = fields.Float('Longueur externe (mm)', digits=(14,2), tracking=True)
    is_emb_larg_externe           = fields.Float('Largeur externe (mm)' , digits=(14,2), tracking=True)
    is_emb_haut_externe           = fields.Float('Hauteur externe (mm)' , digits=(14,2), tracking=True)
    is_emb_haut_plie              = fields.Float('Hauteur plié (mm)'    , digits=(14,2), tracking=True, help="0 = non pliable")
    is_emb_masse                  = fields.Float('Masse (en kg)'        , digits=(14,3), tracking=True)
    #***************************************************************************

    #** Onglet 'Code CAS' pour REACH pour les matière **************************
    is_code_cas_vsb               = fields.Boolean('Visibilité onglet Code CAS vsb', store=False, compute='_compute')
    is_code_cas_ids               = fields.One2many('is.product.code.cas', 'product_id', u"Code CAS")
    #***************************************************************************

    is_weight_delta = fields.Float("Ecart entre poids brut et poids net", tracking=True, compute='_compute_weight_delta', readonly=True, store=True,digits=(12,4))
    is_emplacement_declaration_prod_id = fields.Many2one('stock.location', "Emplacement déclaration prod", tracking=True, domain="[('usage', '=', 'internal')]")
    is_code_fabrication = fields.Char('Code fabrication', tracking=True, help="Champ 'Codefabrication' pour EDI PO/Weidplas à remettre sur étiquette GALIA et BL")


    #TODO à revoir car cela n'est plus executé avec Odoo 16
    _defaults = {        
        'list_price': 0.0,
        'standard_price': 0.0,
        'lot_mini': 0.0,
        'multiple': 1.0,
        'delai_fabrication': 0.0,
        'temps_realisation': 0.0,
    }


    def _auto_init(self):
        # 1. Laisser Odoo exécuter son initialisation standard d'abord
        res = super(product_template, self)._auto_init()
        
        # 2. Création de l'index pour le stock de sécurité (Filtre partiel)
        self._cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_product_template_secu 
            ON product_template (is_stock_secu) 
            WHERE active = true AND is_stock_secu > 0;
        """)
        
        # 3. Création de l'index fonctionnel sur le Substring du code article
        self._cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_product_template_code_sub6 
            ON product_template (substring(is_code from 1 for 6));
        """)

        return res


    @api.model
    def _search(self, args, offset=0, limit=None, order=None, count=False, access_rights_uid=None):
        context = self._context
        is_article_commande_id = context.get('is_article_commande_id')
        if is_article_commande_id:
            args = args.copy()
            products = self.env['product.product'].search([('id','=',is_article_commande_id)])
            for product in products:
                args.append((('id', '=', product.product_tmpl_id.id)))
        else:
            pricelist_id = context.get('pricelist')
            if pricelist_id:
                date = context.get('date') or datetime.now().date()
                ids=[]
                versions = self.env['product.pricelist.version'].search([('pricelist_id','=',pricelist_id)], order="name desc")
                for v in  versions:
                    if ((v.date_start is False) or (v.date_start <= date)) and ((v.date_end is False) or (v.date_end >= date)):
                        for line in v.item_ids:
                            ids.append(line.product_id.product_tmpl_id.id)
                args = args.copy()
                args.append((('id', 'in', ids)))
        
        return super(product_template, self)._search(args, offset=offset, limit=limit, order=order, count=count, access_rights_uid=access_rights_uid)


    def _name_search(self, name='', args=None, operator='ilike', limit=100, name_get_uid=None):
        if args is None:
            args = []

        if name:
            filtre = ['|',('is_code','ilike', name),('name','ilike', name)]
            ids = list(self._search(filtre + args, limit=limit))
            #ids = self.search(cr, user, ['|',('is_code','ilike', name),('name','ilike', name)], limit=limit, context=context)
        else:
            ids = list(self._search(args, limit=limit))
            #ids = self.search(cr, user, args, limit=limit, context=context)

        search_domain = [('name', operator, name)]
        if ids:
            search_domain.append(('id', 'not in', ids))
        ids += list(self._search(search_domain + args, limit=limit))

        return ids


    @api.depends('weight','weight_net')
    def _compute_weight_delta(self):
        for obj in self:
            delta=obj.weight-obj.weight_net
            obj.is_weight_delta=delta


    def copy(self, default=None):
        if default is None:
            default = {}
        default.update({
            'is_code'                 : self.is_code + ' (copie)',
            'name'                    : self.name,  # Conserver la désignation sans "(copie)"
            'company_id'              : self.company_id.id,
            'property_account_income_id' : self.property_account_income_id,
            'property_account_expense_id': self.property_account_expense_id,
        })
        res=super(product_template, self).copy(default)
        model = self.env['product.supplierinfo']
        for item in self.seller_ids:
            vals = {
                'product_tmpl_id': res.id,
                'partner_id'     : item.partner_id.id,
                'product_name'   : item.product_name,
                'sequence'       : item.sequence,
                'product_code'   : item.product_code,
                'min_qty'        : item.min_qty,
                'delay'          : item.delay,
            }
            id = model.create(vals)
        model = self.env['product.packaging']
        for product in res.product_variant_ids:
            for item in self.packaging_ids:
                vals = {
                    'product_id': product.id,
                    'company_id': self.company_id.id,
                    #'ean'            : item.ean,
                    'qty'            : item.qty,
                    'ul'             : item.ul.id,
                    'ul_qty'         : item.ul_qty,
                    'rows'           : item.rows,
                    'ul_container'   : item.ul_container.id,
                    #'weight'         : item.weight,
                }
                id = model.create(vals)
        model = self.env['is.product.client']
        for item in self.is_client_ids:
            vals = {
                'product_id'         : res.id,
                'client_id'          : item.client_id.id,
                'client_defaut'      : item.client_defaut,
                'lot_livraison'      : item.lot_livraison,
                'multiple_livraison' : item.multiple_livraison,
            }
            id = model.create(vals)





        return res


    def get_uc(self):
        uc=0
        for obj in self:
            if obj.packaging_ids:
                uc=obj.packaging_ids[0].qty
        if uc==0:
            uc=1
        return uc

    def get_um(self):
        um=0
        for obj in self:
            if obj.packaging_ids:
                um=obj.packaging_ids[0].qty*obj.packaging_ids[0].rows*obj.packaging_ids[0].ul_qty
        if um==0:
            um=self.get_uc()
        return um


    def corriger_stock_negatif_action(self):
        for obj in self:
            products=self.env['product.product'].search([('product_tmpl_id','=',obj.id)])
            for product in products:
                quants=self.env['stock.quant'].search([('product_id','=',product.id)])
                locations=[]
                for quant in quants:
                    if quant.location_id.usage=='internal' and quant.quantity<0:
                        location=quant.location_id
                        if location not in locations:
                            locations.append(location)
                for location in locations:
                    vals={
                        'name': product.is_code+u' (Correction stock négatif)',
                        'location_id': location.id,
                        'filter':'product',
                        'product_id': product.id,
                    }
                    inventory=self.env['stock.inventory'].create(vals)
                    inventory.demarrer_inventaire_action()
                    create_date=False
                    qty=0
                    for line in inventory.line_ids:
                        if line.theoretical_qty<0:
                            qty=qty-line.theoretical_qty
                            line.product_qty=0
                    for line in inventory.line_ids:
                        if line.theoretical_qty>0:
                            if line.theoretical_qty>=qty:
                                line.product_qty=line.theoretical_qty-qty
                                qty=0
                            else:
                                qty=qty-line.theoretical_qty
                                line.product_qty=0
                            if qty<=0:
                                break
                    inventory.valider_inventaire_action()


    def _name_get(self):
        for obj in self:
            name = "%s %s"%(obj.is_code, obj.name)
            return name


    def name_get(self):
        res = []
        for obj in self:
            name=obj._name_get()
            res.append((obj.id,name))
        return res






    # def name_search(self, cr, user, name='', args=None, operator='ilike', context=None, limit=100):
    #     if not args:
    #         args = []
    #     if name:
    #         ids = self.search(cr, user, ['|',('is_code','ilike', name),('name','ilike', name)], limit=limit, context=context)
    #     else:
    #         ids = self.search(cr, user, args, limit=limit, context=context)
    #     result = self.name_get(cr, user, ids, context=context)
    #     return result


    @api.onchange('segment_id')
    def onchange_segment_id(self):
        domain = []
        vals = {
            'family_id': False,
            'sub_family_id': False,
        }
        self.write(vals)

        
    @api.onchange('family_id')
    def onchange_family_id(self):
        self.sub_family_id=False
      

    def get_lot_livraison(self, product, client):
        lot_livraison=1
        product_client=self.env['is.product.client'].search([
            ('client_id'    , '=', client.id),
            ('product_id'   , '=', product.id),
        ])
        if len(product_client)>0:
            lot_livraison=product_client.lot_livraison
        return lot_livraison


    def get_arrondi_lot_livraison(self, product, partner, qty):
        #product=self.env['product.product'].browse(product_id)
        product_client=self.env['is.product.client'].search([
            ('client_id'    , '=', partner.id),
            ('product_id'   , '=', product.product_tmpl_id.id),
        ])
        if len(product_client)>0:
            lot      = product_client.lot_livraison
            multiple = product_client.multiple_livraison
            if multiple==0:
                multiple=1
            if qty<lot:
                qty=lot
            else:
                delta=qty-lot
                qty=lot+multiple*ceil(delta/multiple)
        return qty



class product_product(models.Model):
    _inherit = 'product.product'
    _order   = 'is_code'


    def _auto_init(self):
        # 1. Laisser Odoo exécuter son initialisation standard d'abord
        res = super(product_product, self)._auto_init()
        
        self._cr.execute("""
            CREATE INDEX IF NOT EXISTS idx_product_product_tmpl_id 
            ON product_product (product_tmpl_id);
        """)
        return res


    def _name_get(self):
        for obj in self:
            name = "%s %s"%(obj.is_code, obj.name)
            return name


    def name_get(self):
        res = []
        for obj in self:
            name=obj._name_get() #is_code+" "+obj.name
            res.append((obj.id,name))
        return res




    @api.model
    def _search(self, args, offset=0, limit=None, order=None, count=False, access_rights_uid=None):
        context = self._context
        is_article_commande_id = context.get('is_article_commande_id')
        if is_article_commande_id:
            args = args.copy()
            args.append((('id', '=', is_article_commande_id)))
        else:
            pricelist_id = context.get('pricelist')
            if pricelist_id:
                date = context.get('date') or datetime.now().date()
                ids=[]
                versions = self.env['product.pricelist.version'].search([('pricelist_id','=',pricelist_id)], order="name desc")
                for v in  versions:
                    if ((v.date_start is False) or (v.date_start <= date)) and ((v.date_end is False) or (v.date_end >= date)):
                        for line in v.item_ids:
                            ids.append(line.product_id.id)

                args = args.copy()
                args.append((('id', 'in', ids)))
        
        return super(product_product, self)._search(args, offset=offset, limit=limit, order=order, count=count, access_rights_uid=access_rights_uid)



    def _name_search(self, name='', args=None, operator='ilike', limit=100, name_get_uid=None):
        if args is None:
            args = []

        if name:
            filtre = ['|',('is_code','ilike', name),('name','ilike', name)]
            ids = list(self._search(filtre + args, limit=limit))
            #ids = self.search(cr, user, ['|',('is_code','ilike', name),('name','ilike', name)], limit=limit, context=context)
        else:
            ids = list(self._search(args, limit=limit))
            #ids = self.search(cr, user, args, limit=limit, context=context)

        search_domain = [('name', operator, name)]
        if ids:
            search_domain.append(('id', 'not in', ids))
        ids += list(self._search(search_domain + args, limit=limit))

        return ids

    #def get_stock(self, product_id, control_quality=False, location=False):
    def get_stock(self, control_quality=False, location=False):
        cr=self._cr
        SQL="""
            select sum(sq.quantity) 
            from stock_quant sq inner join stock_location sl on sq.location_id=sl.id
            where sq.product_id="""+str(self.id)+""" 
                  and sl.usage='internal' and sl.active='t' """
        if control_quality:
            SQL=SQL+" and sl.control_quality='"+str(control_quality)+"' "
        if location:
            SQL=SQL+" and sl.name='"+str(location)+"' "
        cr.execute(SQL)
        result = cr.fetchall()
        stock=0
        for row in result:
            stock=row[0] or 0
        return stock

    def get_stock_lot(self, location=False):
        cr=self._cr
        SQL = """
            select lot.name, sum(sq.quantity)
            from stock_quant sq inner join stock_location sl on sq.location_id=sl.id INNER JOIN stock_lot lot ON sq.lot_id=lot.id
            where sq.product_id="""+str(self.id)+""" 
                  and sl.usage='internal' and sl.active='t'
            """
        if location:
            SQL += " and sl.name='"+str(location)+"' "
        SQL += "group by lot.name order by lot.name;"
        cr.execute(SQL)
        result = cr.fetchall()
        lots = []
        for row in result:
            lots.append(f'{row[0]}:{int(row[1])}')
        return '\n'.join(lots)

    def init(self):
        start = time.time()
        cr = self._cr
        cr.execute("""
            CREATE OR REPLACE FUNCTION is_qt_par_uc(productid integer) RETURNS float AS $$
            BEGIN
                RETURN (select qty from public.product_packaging where product_id=productid order by id limit 1);
            END;
            $$ LANGUAGE plpgsql;
                   
            CREATE OR REPLACE FUNCTION get_account_expense(pt_id integer) RETURNS integer AS $$
            BEGIN
                RETURN (
                    select aa.code
                    from (
                        select substring(value_reference, 17)::int account_id
                        from ir_property ip 
                        where ip.name='property_account_expense_id' and res_id=concat('product.template,',pt_id)
                        limit 1
                    ) property inner join account_account aa on account_id=aa.id
                );
            END;
            $$ LANGUAGE plpgsql;
        """)
        _logger.info('## init product.product is_qt_par_uc en %.2fs'%(time.time()-start))




# class product_uom(models.Model):
#     _inherit = 'product.uom'

#     _order   = 'category_id,name'


