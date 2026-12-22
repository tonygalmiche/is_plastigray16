# -*- coding: utf-8 -*-
from odoo import models,fields,api
from odoo.exceptions import ValidationError, UserError
from markupsafe import Markup, escape
from xmlrpc import client as xmlrpclib
import base64
import math
import os
import subprocess
import logging
_logger = logging.getLogger(__name__)


_STATE = [
    ('brouillon', 'À imprimer'),
    ('termine'  , 'Imprimé'),
    ('erreur'   , "Erreur d'impression"),
]

_TYPE_ETI = [
    ('OF'      , 'OF'),
    ('Commande', 'Commande'),
    ('CodePG'  , 'Code PG'),
]

_NB_MAX_ETIQUETTES = 200

# Anomalies des UC du site, dans l'ordre d'affichage. Au-delà de _NB_MAX_DETAIL cartons, une seule ligne par type
_TYPE_ANOMALIE = [
    ('reimpression' , "Réimpressions"),
    ('quantite_eti' , "Quantité changée"),
    ('quantite'     , "Quantité de l'UC du site modifiée"),
    ('livree'       , "Déjà livrées"),
    ('liste_servir' , "Sur une liste à servir"),
    ('bon_transfert', "Sur un bon de transfert"),
    ('double'       , "En double sur le site"),
    ('ecart'        , "Quantité différente entre Odoo 0 et l'UC du site"),
    ('archivee'     , "UC d'une UM archivée, non modifiées"),
]
_NB_MAX_DETAIL = 5

# Lignes de commande prises en compte par creer_etiquette
_LIGNE_AVEC_ETIQUETTE = [('product_id.is_category_id','!=',False), ('product_id.is_gestionnaire_id','!=',False)]

# Champs saisis : leur modification annule les mots de passe déjà acceptés
_SAISIE = ['type_eti', 'production_id', 'purchase_id', 'purchase_line_id', 'article_id', 'carton_debut', 'carton_fin', 'quantite']

# Champs remplis uniquement par le programme (avec sudo), ignorés s'ils viennent du navigateur ou d'un appel externe
_PROTEGES = [
    'name', 'state', 'code', 'ligne_ids', 'anomalies', 'date_impression', 'user_id', 'fichier', 'fichier_nom', 'message',
    'quantite_autorisee', 'reimpression_autorisee',
]


class is_impression_galia(models.Model):
    _name        = 'is.impression.galia'
    _inherit     = ['mail.thread']
    _description = "Impression des étiquettes Galia des UC"
    _order       = 'id desc'


    def _get_imprimante_id(self):
        user = self.env.user
        return user.is_zebra_id or user.company_id.is_zebra_id


    name            = fields.Char("N°", readonly=True, copy=False, index=True)
    state           = fields.Selection(_STATE, "État", default='brouillon', required=True, readonly=True, copy=False, tracking=True, index=True)
    type_eti        = fields.Selection(_TYPE_ETI, "Type étiquette", default='OF', required=True)
    production_id   = fields.Many2one('mrp.production', "OF", domain=[('state','!=','cancel')], index=True)
    purchase_id     = fields.Many2one('purchase.order', "Commande", index=True)
    purchase_line_id = fields.Many2one('purchase.order.line', "Ligne de commande", domain="[('order_id','=',purchase_id),('product_id.is_category_id','!=',False),('product_id.is_gestionnaire_id','!=',False)]")
    purchase_nb_lignes = fields.Integer("Nombre de lignes de la commande", compute='_compute_purchase_nb_lignes')
    article_id      = fields.Many2one('product.product', "Code PG", index=True)
    code            = fields.Char("N° OF, commande ou code PG", compute='_compute_code', store=True, index=True, help="N° enregistré dans Odoo 0 : n° d'OF, n° de commande (suivi de /n° de ligne à partir de la 2e ligne) ou code PG")
    carton_debut    = fields.Integer("Premier carton")
    carton_fin      = fields.Integer("Dernier carton")
    quantite        = fields.Integer("Pièces par carton", help="Vide : quantité de l'étiquette déjà imprimée, sinon celle du conditionnement")
    imprimante_id   = fields.Many2one('is.raspberry.zebra', "Imprimante", default=lambda self: self._get_imprimante_id(), tracking=True)
    fichier_zpl     = fields.Boolean("Code ZPL sans imprimer", help="Fichier ZPL à télécharger, à la place de l'impression")
    user_id         = fields.Many2one('res.users', "Imprimé par", readonly=True, copy=False, index=True)
    date_impression = fields.Datetime("Imprimé le", readonly=True, copy=False, index=True)
    ligne_ids       = fields.One2many('is.impression.galia.ligne', 'impression_id', "Étiquettes", readonly=True, copy=False)
    anomalies       = fields.Html("Anomalies à l'impression", readonly=True, copy=False, sanitize=False, help="Anomalies telles qu'elles étaient au moment de l'impression")
    message         = fields.Char("Message", readonly=True, copy=False)
    fichier         = fields.Binary("Code ZPL", readonly=True, copy=False, attachment=True)
    fichier_nom     = fields.Char("Nom du fichier", readonly=True, copy=False)

    # Mots de passe jamais enregistrés : contrôlés et retirés par create et write, seul l'accord est gardé
    mdp_quantite           = fields.Char("Mot de passe pour changer la quantité", store=False, copy=False)
    mdp_reimprimer         = fields.Char("Mot de passe pour réimprimer", store=False, copy=False)
    quantite_autorisee     = fields.Boolean("Changement de quantité autorisé", readonly=True, copy=False)
    reimpression_autorisee = fields.Boolean("Réimpression autorisée", readonly=True, copy=False)

    nb_etiquettes      = fields.Integer("Nombre d'étiquettes", compute='_compute_nb_etiquettes', store=True, help="Étiquettes imprimées (0 tant que l'impression n'est pas lancée)")
    product_id         = fields.Many2one('product.product', "Article", compute='_compute_analyse')
    analyse_html       = fields.Html("Contrôle", compute='_compute_analyse', sanitize=False)
    bloquant           = fields.Boolean("Impression impossible", compute='_compute_analyse')
    besoin_quantite    = fields.Boolean("Mot de passe quantité nécessaire", compute='_compute_analyse')
    besoin_reimprimer  = fields.Boolean("Mot de passe réimpression nécessaire", compute='_compute_analyse')


    @api.depends('ligne_ids')
    def _compute_nb_etiquettes(self):
        for obj in self:
            obj.nb_etiquettes = len(obj.ligne_ids)


    def _lignes_commande(self):
        """Lignes de la commande dans l'ordre utilisé par creer_etiquette pour le n° de ligne : les articles sans catégorie
        ou sans gestionnaire (frais, transport...) n'ont pas d'étiquette et ne comptent pas"""
        self.ensure_one()
        if not self.purchase_id:
            return self.env['purchase.order.line']
        return self.env['purchase.order.line'].search([('order_id','=',self.purchase_id._origin.id)]+_LIGNE_AVEC_ETIQUETTE, order='id')


    @api.depends('purchase_id')
    def _compute_purchase_nb_lignes(self):
        for obj in self:
            obj.purchase_nb_lignes = len(obj._lignes_commande())


    @api.depends('type_eti', 'production_id', 'purchase_id', 'purchase_line_id', 'article_id')
    def _compute_code(self):
        for obj in self:
            code = False
            if obj.type_eti=='OF':
                code = obj.production_id.name
            if obj.type_eti=='Commande' and obj.purchase_id:
                code = obj.purchase_id.name
                ids  = obj._lignes_commande().ids
                ligne_id = obj.purchase_line_id._origin.id
                # 1re ligne : n° de commande seul, comme dans le programme PHP
                if ligne_id in ids[1:]:
                    code = "%s/%s"%(code, ids.index(ligne_id)+1)
            if obj.type_eti=='CodePG':
                code = obj.article_id.is_code
            obj.code = code


    @api.onchange('purchase_id')
    def _onchange_purchase_id(self):
        self.purchase_line_id = self._lignes_commande()[:1]


    @api.depends('state', 'anomalies', 'type_eti', 'code','carton_debut', 'carton_fin', 'quantite', 'imprimante_id', 'fichier_zpl')
    def _compute_analyse(self):
        for obj in self:
            if obj.state!='brouillon':
                obj.product_id        = obj._rechercher_article()[0]
                obj.analyse_html      = obj.anomalies
                obj.bloquant          = False
                obj.besoin_quantite   = False
                obj.besoin_reimprimer = False
                continue
            res = obj._analyser()
            obj.product_id        = res['product']
            obj.analyse_html      = obj._analyse_html(res)
            obj.bloquant          = bool(res['erreurs']) or not res['lignes']
            obj.besoin_quantite   = res['besoin_quantite']
            obj.besoin_reimprimer = res['besoin_reimprimer']


    @api.onchange('type_eti', 'production_id', 'purchase_id', 'purchase_line_id', 'article_id')
    def _onchange_code(self):
        "Prochain carton proposé"
        if self.state=='brouillon':
            self.carton_debut = self.carton_fin = self._analyser(cartons=False)['prochain']


    @api.onchange('carton_debut')
    def _onchange_carton_debut(self):
        "Un seul carton par défaut, pour ne pas imprimer toute une plage par erreur"
        self.carton_fin = self.carton_debut


    #** Enregistrement et mots de passe ***************************************
    def _preparer_vals(self, vals):
        "Retire les mots de passe et les champs protégés. Un mot de passe correct est remplacé par un accord"
        vals = dict(vals)
        mdp_quantite   = vals.pop('mdp_quantite', False)
        mdp_reimprimer = vals.pop('mdp_reimprimer', False)
        if self.env.su:
            return vals
        for champ in _PROTEGES:
            vals.pop(champ, None)
        company = self.env.company.sudo()
        if any(champ in vals for champ in _SAISIE):
            vals['quantite_autorisee']     = False
            vals['reimpression_autorisee'] = False
        if mdp_quantite:
            vals['quantite_autorisee'] = mdp_quantite==company.is_mdp_quantite
        if mdp_reimprimer:
            vals['reimpression_autorisee'] = mdp_reimprimer==company.is_mdp_reimprimer
        return vals


    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._preparer_vals(vals) for vals in vals_list]
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code('is.impression.galia')
        return super().create(vals_list)


    def write(self, vals):
        vals = self._preparer_vals(vals)
        if not self.env.su:
            for obj in self:
                if obj.state!='brouillon' and any(champ in vals for champ in _SAISIE+['fichier_zpl']):
                    raise UserError("Impression %s déjà faite : elle n'est plus modifiable"%obj.name)
        return super().write(vals)


    #** Odoo 0 ****************************************************************
    def _executer_odoo0(self, methode, args, kwargs=None):
        "Appel XML-RPC des étiquettes Galia d'Odoo 0"
        company = self.env.company.sudo()
        URL, DB = company.is_url_odoo0, company.is_nom_base_odoo0
        if not URL or not DB:
            raise ValidationError("Odoo 0 non paramétré dans la fiche société : cet écran s'utilise dans la base d'un site")
        try:
            sock = xmlrpclib.ServerProxy('%s/xmlrpc/2/object'%URL)
            return sock.execute_kw(DB, 2, company.is_mdp_admin, 'is.galia.base', methode, args, kwargs or {})
        except Exception:
            _logger.exception("Impression Galia : odoo0 : %s", methode)
            raise ValidationError("Problème de connexion sur %s ou sur la base %s (%s)"%(URL, DB, methode))


    def _get_soc(self):
        soc = self.env.company.sudo().is_code_societe or ''
        if not soc.isdigit():
            raise ValidationError("Code société non renseigné dans la fiche société")
        return int(soc)


    def _lire_etiquettes(self, domain, limit=None, order='num_carton,id'):
        self.ensure_one()
        domain = [('soc','=',self._get_soc()), ('type_eti','=',self.type_eti), ('num_of','=',(self.code or '').strip())]+domain
        kwargs = {'fields': ['num_eti','num_carton','qt_pieces'], 'order': order, 'context': {'active_test': False}}
        if limit:
            kwargs['limit'] = limit
        return self._executer_odoo0('search_read', [domain], kwargs)


    #** Contrôles avant impression ********************************************
    def _rechercher_article(self):
        "Article et OF, avec les mêmes règles que creer_etiquette"
        self.ensure_one()
        code       = (self.code or '').strip()
        product    = self.env['product.product'].sudo()
        production = self.env['mrp.production'].sudo()
        if code and self.type_eti=='OF':
            production = production.search([('name','=',code),('state','!=','cancel')], limit=1)
            product    = production.product_id
        if code and self.type_eti=='Commande':
            numero, _sep, ligne = code.partition('/')
            offset = max(int(ligne)-1, 0) if ligne.isdigit() else 0
            product = self.env['purchase.order.line'].sudo().search([('order_id.name','=',numero)]+_LIGNE_AVEC_ETIQUETTE, order='id', offset=offset, limit=1).product_id
        if code and self.type_eti=='CodePG':
            product = product.search([('is_code','=',code)], limit=1)
        return product, production


    def _imprimante_arretee(self):
        "Imprimante arrêtée dans CUPS : les étiquettes resteraient en attente sans aucun message"
        self.ensure_one()
        if not self.imprimante_id or self.fichier_zpl:
            return False
        try:
            res = subprocess.run(
                ['lpstat', '-p', self.imprimante_id.name], capture_output=True, timeout=5, env=dict(os.environ, LC_ALL='C'),
            )
            return b' disabled ' in res.stdout
        except (OSError, subprocess.TimeoutExpired):
            return False


    def _prochain_carton(self, dernier, prevus):
        "Carton suivant, sans tenir compte d'un carton imprimé par erreur loin au-delà du nombre prévu de l'OF"
        if not prevus or dernier<=prevus:
            return dernier+1
        derniers = self._lire_etiquettes([('num_carton','<=',prevus)], limit=1, order='num_carton desc')
        prochain = (derniers and derniers[0]['num_carton'] or 0)+1
        # OF qui a réellement dépassé le nombre prévu : on continue après les cartons qui se suivent
        suivants = self._lire_etiquettes([('num_carton','>=',prochain),('num_carton','<',1000000)], order='num_carton')
        for etiquette in suivants:
            if etiquette['num_carton']!=prochain:
                break
            prochain += 1
        return prochain


    def _analyser(self, cartons=True):
        """Contrôle de la saisie, utilisé à l'écran et refait au moment d'imprimer.
        erreurs : bloquantes ; anomalies : en orange, jamais bloquantes"""
        self.ensure_one()
        res = {
            'product': self.env['product.product'], 'erreurs': [], 'anomalies': [], 'infos': [], 'lignes': [],
            'dernier': 0, 'prochain': 1, 'besoin_quantite': False, 'besoin_reimprimer': False,
        }
        if not (self.code or '').strip():
            return res
        product, production = self._rechercher_article()
        if not product:
            res['erreurs'].append("%s %s : aucun article avec une étiquette (catégorie et gestionnaire obligatoires)"%(dict(_TYPE_ETI).get(self.type_eti), self.code))
            return res
        if not product.is_category_id or not product.is_gestionnaire_id:
            res['erreurs'].append("%s : catégorie ou gestionnaire de l'article non renseigné"%product.display_name)
            return res
        res['product'] = product
        conditionnement = int(product.packaging_ids[:1].qty or 1)
        try:
            # Limite : ignore un n° d'étiquette saisi par erreur à la place du n° de carton
            derniers = self._lire_etiquettes([('num_carton','<',1000000)], limit=1, order='num_carton desc')
            res['dernier'] = derniers and derniers[0]['num_carton'] or 0
            prevus = production and math.ceil(production.product_qty/conditionnement) or 0
            if not cartons:
                res['prochain'] = self._prochain_carton(res['dernier'], prevus)
                return res
            info = "%s · %s pièces par carton"%(product.display_name, conditionnement)
            if prevus:
                info += " · %s cartons prévus"%prevus
            info += " · dernier carton imprimé : %s"%(res['dernier'] or 'aucun')
            res['infos'].append(info)

            debut, fin, quantite = self.carton_debut, self.carton_fin, self.quantite
            if debut<=0:
                res['erreurs'].append("Le premier carton doit être supérieur à 0")
            if fin<debut:
                res['erreurs'].append("Le dernier carton doit être supérieur ou égal au premier")
            if fin-debut+1>_NB_MAX_ETIQUETTES:
                res['erreurs'].append("Impossible d'imprimer plus de %s étiquettes à la fois (%s demandées)"%(_NB_MAX_ETIQUETTES, fin-debut+1))
            if quantite<0:
                res['erreurs'].append("La quantité ne peut pas être négative")
            if res['erreurs']:
                return res
            existantes = {e['num_carton']: e for e in self._lire_etiquettes([('num_carton','>=',debut),('num_carton','<=',fin)])}
        except ValidationError as e:
            res['erreurs'].append(e.args[0])
            return res

        if prevus and fin>prevus:
            hors = str(fin) if debut==fin else "%s à %s"%(max(debut, prevus+1), fin)
            res['anomalies'].append("Carton %s au-delà du nombre prévu : %s cartons prévus, dernier carton imprimé : %s"%(hors, prevus, res['dernier'] or 'aucun'))
        if self._imprimante_arretee():
            res['anomalies'].append("Imprimante %s arrêtée sur le serveur : les étiquettes resteront en attente"%self.imprimante_id.name)

        ucs = self.env['is.galia.base.uc'].sudo().search([('num_eti','in',[e['num_eti'] for e in existantes.values()])], order='id')
        for carton in range(debut, fin+1):
            etiquette = existantes.get(carton) or {}
            num_eti   = etiquette.get('num_eti') or 0
            avant     = etiquette.get('qt_pieces') or 0
            ucs_eti   = ucs.filtered(lambda uc: uc.num_eti==num_eti) if num_eti else ucs.browse()
            # Seules les UC d'une UM active sont mises à jour, et seulement si la quantité est saisie
            a_modifier = ucs_eti.filtered(lambda uc: quantite and uc.um_id.active and uc.qt_pieces!=quantite)
            ligne = {
                'num_carton': carton,
                'num_eti'   : num_eti,
                'avant'     : avant,
                'quantite'  : quantite or avant or conditionnement,
                'reference' : avant or conditionnement,
                'ucs'       : ucs_eti,
                'a_modifier': a_modifier,
            }
            ligne['anomalies'] = self._anomalies_uc(ligne)
            res['lignes'].append(ligne)
            if num_eti:
                res['besoin_reimprimer'] = True
            if quantite and (quantite!=(avant or conditionnement) or a_modifier):
                res['besoin_quantite'] = True
        res['anomalies'] += self._regrouper_anomalies(res['lignes'])
        return res


    def _message_stock(self, uc, quantite):
        "Le stock n'est jamais modifié par un changement de quantité d'une UC"
        ecart = abs(uc.qt_pieces-quantite)
        return "Le stock n'est pas modifié : %s pièces déjà déclarées, l'UC passe à %s. Écart de %s pièces à corriger dans le stock si besoin."%(uc.qt_pieces, quantite, ecart)


    def _anomalies_uc(self, ligne):
        "Anomalies des UC du site pour un carton : liste de (type, document lié, texte détaillé)"
        res   = []
        ucs   = ligne['ucs']
        titre = "Carton %s, UC %s"%(ligne['num_carton'], ligne['num_eti'])
        if ligne['num_eti']:
            res.append(('reimpression', False, "%s : réimpression, étiquette déjà imprimée"%titre))
        # Si une UC du site est modifiée, le message de l'UC indique déjà le changement de quantité
        if ligne['quantite']!=ligne['reference'] and not ligne['a_modifier']:
            changement = "%s → %s pièces"%(ligne['reference'], ligne['quantite'])
            res.append(('quantite_eti', changement, "Carton %s : quantité changée, %s"%(ligne['num_carton'], changement)))
        if len(ucs)>1:
            res.append(('double', False, "%s : en double sur le site (%s UC)"%(titre, len(ucs))))
        for uc in ucs:
            um   = uc.um_id
            lieu = "UM %s%s, emplacement %s"%(um.name or '?', '' if um.active else ' archivée', um.location_id.name or '?')
            if uc.stock_move_id or um.location_id.usage=='customer':
                bl = uc.stock_move_id.picking_id.name
                res.append(('livree', bl and "BL %s"%bl,"%s : déjà livrée%s (%s)"%(titre, bl and ", BL %s"%bl or '', lieu)))
            elif um.liste_servir_id:
                res.append(('liste_servir', um.liste_servir_id.name, "%s : sur la liste à servir %s (%s)"%(titre, um.liste_servir_id.name, lieu)))
            elif um.bon_transfert_id:
                res.append(('bon_transfert', um.bon_transfert_id.name, "%s : sur le bon de transfert %s (%s)"%(titre, um.bon_transfert_id.name, lieu)))
            if uc.qt_pieces!=ligne['avant']:
                res.append(('ecart', False, "%s : quantité différente, %s dans Odoo 0 et %s dans l'UC du site (%s)"%(titre, ligne['avant'], uc.qt_pieces, lieu)))
            if uc in ligne['a_modifier']:
                res.append(('quantite', False, "%s déjà sur le site : %s → %s (%s). %s"%(titre, uc.qt_pieces, ligne['quantite'], lieu, self._message_stock(uc, ligne['quantite']))))
            elif not um.active and (len(ucs)>1 or self.quantite):
                res.append(('archivee', False, "%s : UC de l'UM archivée %s non modifiée (%s pièces)"%(titre, um.name or '?', uc.qt_pieces)))
        return res


    def _regrouper_anomalies(self, lignes):
        """Anomalies des UC à l'écran : détail par carton jusqu'à _NB_MAX_DETAIL cartons du même type d'anomalie, une seule
        ligne au-delà. Le détail de chaque carton reste dans la liste des étiquettes après l'impression"""
        res = []
        for type_anomalie, titre in _TYPE_ANOMALIE:
            cartons, documents, textes = [], [], []
            for ligne in lignes:
                for type_ligne, document, texte in ligne['anomalies']:
                    if type_ligne==type_anomalie:
                        textes.append(texte)
                        if ligne['num_carton'] not in cartons:
                            cartons.append(ligne['num_carton'])
                        if document and document not in documents:
                            documents.append(document)
            if len(cartons)<=_NB_MAX_DETAIL:
                res += textes
                continue
            message = "%s (%s) : cartons %s"%(titre, len(cartons), self._plages(cartons))
            if documents:
                suite = "…" if len(documents)>_NB_MAX_DETAIL else ""
                message += ". %s%s"%(', '.join(documents[:_NB_MAX_DETAIL]), suite)
            if type_anomalie=='quantite':
                avant = sum(uc.qt_pieces for ligne in lignes for uc in ligne['a_modifier'])
                apres = sum(ligne['quantite'] for ligne in lignes for uc in ligne['a_modifier'])
                message += ". Le stock n'est pas modifié : %s pièces déjà déclarées, les UC passent à %s au total. Écart de %s pièces à corriger dans le stock si besoin."%(avant, apres, abs(avant-apres))
            res.append(message)
        return res


    def _liste_html(self, messages, couleur, fond):
        if not messages:
            return Markup('')
        lignes = Markup('').join(Markup('<div>%s</div>')%message for message in messages)
        return Markup('<div style="border-left:5px solid %s;background-color:%s;padding:4px 8px;margin-bottom:6px">%s</div>')%(couleur, fond, lignes)


    def _analyse_html(self, res):
        html  = self._liste_html(res['erreurs'], '#dc3545', '#f8d7da')
        html += self._liste_html(res['anomalies'], '#fd7e14', '#ffe5d0')
        html += self._liste_html(res['infos'], '#17a2b8', '#e2f3f6')
        if res['lignes']:
            html += self._liste_html([self._resume(res['lignes'])], '#28a745', '#e6f4ea')
        return html


    def _plages(self, cartons):
        "[1,2,3,7] => '1 à 3, 7'"
        plages = []
        for carton in cartons:
            if plages and carton==plages[-1][1]+1:
                plages[-1][1] = carton
            else:
                plages.append([carton, carton])
        return ', '.join(str(debut) if debut==fin else "%s à %s"%(debut, fin) for debut, fin in plages)


    def _resume(self, lignes):
        "Résumé en une ligne, sans la liste des cartons (jusqu'à 200)"
        reimpressions = [ligne['num_carton'] for ligne in lignes if ligne['num_eti']]
        nb_nouvelles  = len(lignes)-len(reimpressions)
        parties = []
        if nb_nouvelles:
            parties.append("%s %s"%(nb_nouvelles, "nouvelles" if nb_nouvelles>1 else "nouvelle"))
        if reimpressions:
            parties.append("%s %s (%s %s)"%(
                len(reimpressions), "réimpressions" if len(reimpressions)>1 else "réimpression",
                "cartons" if len(reimpressions)>1 else "carton", self._plages(reimpressions),
            ))
        quantites = {}
        for ligne in lignes:
            quantites.setdefault(ligne['quantite'], []).append(ligne['num_carton'])
        if len(quantites)==1:
            quantite = "%s pièces par carton"%lignes[0]['quantite']
        else:
            quantite = ' ; '.join("%s pièces (carton %s)"%(qt, self._plages(cartons)) for qt, cartons in quantites.items())
        return "%s %s à imprimer : %s, %s"%(len(lignes), "étiquettes" if len(lignes)>1 else "étiquette", ', '.join(parties), quantite)


    #** Impression ************************************************************
    def imprimer_action(self):
        for obj in self:
            # Double clic ou 2 utilisateurs sur la même fiche
            obj.flush_recordset()
            self.env.cr.execute("SELECT state FROM is_impression_galia WHERE id=%s FOR UPDATE", [obj.id])
            if self.env.cr.fetchone()[0]!='brouillon':
                raise UserError("Impression %s déjà faite"%obj.name)
            if not obj.imprimante_id and not obj.fichier_zpl:
                raise UserError("Imprimante obligatoire")
            res = obj._analyser()
            if res['erreurs'] or not res['lignes']:
                raise UserError("\n".join(res['erreurs']) or "Rien à imprimer")
            manquants = []
            if res['besoin_reimprimer'] and not obj.reimpression_autorisee:
                manquants.append("Étiquettes déjà imprimées : mot de passe pour réimprimer obligatoire (vide ou incorrect)")
            if res['besoin_quantite'] and not obj.quantite_autorisee:
                manquants.append("Quantité changée : mot de passe pour changer la quantité obligatoire (vide ou incorrect)")
            if manquants:
                raise UserError("\n".join(manquants))
            html = obj._liste_html(res['anomalies'], '#fd7e14', '#ffe5d0')

            # UC du site avant Odoo 0 : si une UC est refusée, rien n'est créé ni imprimé
            obj._modifier_ucs(res['lignes'])
            self.env.flush_all()

            zpl = obj._creer_etiquettes(res)
            numeros = {
                e['num_carton']: e['num_eti']
                for e in obj._lire_etiquettes([('num_carton','>=',obj.carton_debut),('num_carton','<=',obj.carton_fin)])
            }
            obj.sudo().write({
                'anomalies'      : html,
                'user_id'        : self.env.uid,
                'date_impression': fields.Datetime.now(),
                'ligne_ids'      : [(0, 0, {
                    'num_carton'    : ligne['num_carton'],
                    'num_eti'       : numeros.get(ligne['num_carton']) or ligne['num_eti'],
                    'reimpression'  : bool(ligne['num_eti']),
                    'quantite_avant': ligne['avant'],
                    'quantite'      : ligne['quantite'],
                    'uc_ids'        : [(6, 0, ligne['ucs'].ids)],
                    'anomalie'      : "\n".join(texte for _type, _document, texte in ligne['anomalies']),
                }) for ligne in res['lignes']],
            })
            obj._envoyer(zpl)
        return True


    def _modifier_ucs(self, lignes):
        "Met à jour la quantité des UC du site et trace la réimpression dans leur chatter"
        self.ensure_one()
        for ligne in lignes:
            for uc in ligne['ucs']:
                message = "Étiquette réimprimée par %s (%s), %s pièces."%(self.env.user.name, self.name, ligne['quantite'])
                if uc in ligne['a_modifier']:
                    message += " %s"%self._message_stock(uc, ligne['quantite'])
                    uc.write({'qt_pieces': ligne['quantite']})
                uc.message_post(body=escape(message))


    def _creer_etiquettes(self, analyse):
        "Création ou réimpression dans Odoo 0. Retourne le code ZPL"
        self.ensure_one()
        company = self.env.company.sudo()
        vals = {
            'ACTION'      : 'OK',
            'Soc'         : self._get_soc(),
            'Etiquette'   : self.type_eti,
            'Imprimante'  : 'ZPL',
            'zzCode'      : (self.code or '').strip(),
            'zzDebut'     : self.carton_debut,
            'zzFin'       : self.carton_fin,
            'zzNbPieces'  : self.quantite,
            'zzValidation': 'OK',
            'zzAction'    : 'Imprimer',
            'user_name'   : self.env.user.name,
        }
        # Seulement si l'accord a été donné ici : sinon Odoo 0 refuse un carton imprimé entre-temps par un autre utilisateur
        if analyse['besoin_quantite']:
            vals['zzMDP1'] = company.is_mdp_quantite
        if analyse['besoin_reimprimer']:
            vals['zzMDP2'] = company.is_mdp_reimprimer
        res = self._executer_odoo0('creer_etiquette', [[0], vals])
        if res.get('Msg'):
            raise UserError("Odoo 0 : %s"%res['Msg'])
        if not res.get('ZPL'):
            raise UserError("Odoo 0 : aucune étiquette créée")
        return res['ZPL']


    def _envoyer(self, zpl):
        """Envoi à l'imprimante. Les étiquettes sont déjà créées : une erreur n'annule rien, le code ZPL est gardé pour
        relancer l'impression sans mot de passe"""
        self.ensure_one()
        vals = {'state': 'termine', 'message': False, 'fichier': False, 'fichier_nom': False}
        fichier = {
            'fichier'    : base64.b64encode(zpl.encode('utf-8')),
            'fichier_nom': "code-zpl-%s.txt"%(self.code or '').strip().replace('/', '-'),
        }
        if self.fichier_zpl:
            vals.update(fichier, message="Code ZPL à télécharger, rien n'a été imprimé")
        else:
            try:
                self.env['is.galia.base'].imprimer_zpl(zpl, imprimante=self.imprimante_id.name)
            except ValidationError as e:
                vals.update(fichier, state='erreur', message="%s Étiquettes créées mais pas imprimées : vérifiez l'imprimante puis relancez."%e.args[0].replace('\n', ' '))
        self.sudo().write(vals)


    def relancer_action(self):
        "Après une erreur d'imprimante : mêmes étiquettes, sans mot de passe, sur l'imprimante de la fiche"
        for obj in self:
            obj.flush_recordset()
            self.env.cr.execute("SELECT state FROM is_impression_galia WHERE id=%s FOR UPDATE", [obj.id])
            if self.env.cr.fetchone()[0]!='erreur' or not obj.fichier:
                raise UserError("Impression %s : rien à relancer"%obj.name)
            if not obj.imprimante_id:
                raise UserError("Imprimante obligatoire")
            obj._envoyer(base64.b64decode(obj.fichier).decode('utf-8'))
        return True


    def voir_etiquettes_action(self):
        for obj in self:
            return {
                'type'     : 'ir.actions.act_window',
                'name'     : "Étiquettes %s"%obj.name,
                'res_model': 'is.impression.galia.ligne',
                'view_mode': 'tree',
                'domain'   : [('impression_id','=',obj.id)],
            }


    def nouvelle_action(self):
        return {
            'type'     : 'ir.actions.act_window',
            'name'     : "Imprimer des étiquettes",
            'res_model': self._name,
            'view_mode': 'form',
            'target'   : 'current',
        }


class is_impression_galia_ligne(models.Model):
    _name        = 'is.impression.galia.ligne'
    _description = "Étiquettes d'une impression Galia"
    _order       = 'impression_id desc, num_carton'
    _rec_name    = 'num_eti'

    impression_id  = fields.Many2one('is.impression.galia', "Impression", required=True, ondelete='cascade', index=True)
    num_carton     = fields.Integer("Carton")
    num_eti        = fields.Integer("N° étiquette", index=True)
    reimpression   = fields.Boolean("Réimpression")
    quantite_avant = fields.Integer("Quantité avant")
    quantite       = fields.Integer("Quantité imprimée")
    uc_ids         = fields.Many2many('is.galia.base.uc', 'is_impression_galia_ligne_uc_rel', 'ligne_id', 'uc_id', "UC du site")
    anomalie       = fields.Text("Anomalies")


class mrp_production(models.Model):
    _inherit = 'mrp.production'

    def impression_galia_action(self):
        "Nouvelle impression d'étiquettes avec le n° d'OF prérempli"
        for obj in self:
            res = self.env['is.impression.galia'].nouvelle_action()
            res['context'] = {'default_type_eti': 'OF', 'default_production_id': obj.id}
            return res
