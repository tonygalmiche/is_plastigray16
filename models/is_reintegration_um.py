# -*- coding: utf-8 -*-
from odoo import models,fields,api
from odoo.exceptions import ValidationError, UserError
from markupsafe import escape
import logging
_logger = logging.getLogger(__name__)


_STATE = [
    ('scan'   , 'UM à scanner'),
    ('termine', 'Terminé'),
    ('annule' , 'Annulé'),
]

# Champs recopiés de l'enregistrement en base vers le formulaire après un scan (on_barcode_scanned est un onchange)
_CHAMPS_FORMULAIRE = [
    'state', 'um_id', 'location_id', 'product_id', 'nb_uc', 'quantite', 'message', 'alerte',
]


class is_reintegration_um(models.Model):
    _name        = 'is.reintegration.um'
    _inherit     = ['mail.thread', 'barcodes.barcode_events_mixin']
    _description = "Réintégrer une UM en production (scan)"
    _order       = 'id desc'


    @api.depends('state', 'um_id')
    def _compute_action_attendue(self):
        for obj in self:
            action_attendue = False
            if obj.state=='scan':
                if not obj.um_id:
                    action_attendue = "Scannez l'UM à réintégrer (PI, C2I), ou l'UC d'une UM d'une seule UC"
                else:
                    action_attendue = "« Réintégrer en production », ou scannez une autre UM"
            obj.action_attendue = action_attendue


    @api.depends('name', 'state', 'um_id', 'location_id', 'product_id', 'nb_uc', 'quantite')
    def _compute_info_html(self):
        couleurs = {'scan': '#17a2b8', 'termine': '#28a745', 'annule': '#8a8f94'}
        for obj in self:
            # N° et état masqués sur smartphone (d-none d-md-flex) : le bandeau « action attendue » suffit
            titre = "<div class='d-none d-md-flex justify-content-between align-items-center'><b>%s</b><span class='badge' style='background-color:%s;color:#fff'>%s</span></div>"%(
                escape(obj.name or ''), couleurs.get(obj.state, '#8a8f94'), escape(dict(_STATE).get(obj.state, '')),
            )
            info = "<div class='lh-sm'>%s"%titre
            if obj.um_id:
                info += "<div class='fs-5'><b>UM %s</b></div>"%escape(obj.um_id.name or '')
                info += "<div>%s</div>"%escape(obj.product_id.display_name or '')
                info += "<b>%s UC</b> · <b>%s pcs</b> · emplacement <b>%s</b>"%(
                    obj.nb_uc, obj.quantite, escape(obj.location_id.name or ''),
                )
            info += "</div>"
            obj.info_html = info


    name            = fields.Char("N°", readonly=True, copy=False, index=True)
    state           = fields.Selection(_STATE, "État", default='scan', required=True, readonly=True, tracking=True, index=True)
    um_id           = fields.Many2one('is.galia.base.um', "UM", readonly=True, tracking=True, index=True)
    location_id     = fields.Many2one('stock.location', "Emplacement d'origine", readonly=True, tracking=True)
    product_id      = fields.Many2one('product.product', "Article", readonly=True)
    nb_uc           = fields.Integer("Nb UC", readonly=True)
    quantite        = fields.Integer("Quantité", readonly=True)
    code            = fields.Char("Code", copy=False, help="Saisie manuelle d'un code-barres (tests sur PC, étiquette illisible) : même traitement que le scan")
    action_attendue = fields.Char("Action attendue", compute='_compute_action_attendue')
    message         = fields.Char("Message", readonly=True, copy=False)
    alerte          = fields.Char("Alerte" , readonly=True, copy=False)
    info_html       = fields.Html("Réintégration", compute='_compute_info_html', sanitize=False)


    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals['name'] = self.env['ir.sequence'].next_by_code('is.reintegration.um')
        return super().create(vals_list)


    def nouveau_action(self):
        "Reprend la fiche en cours de l'utilisateur s'il en a une, sinon en crée une, pour qu'elle existe en base au premier scan"
        obj = self.search([
            ('create_uid', '=', self.env.uid),
            ('state'     , '=', 'scan'),
        ], order='id desc', limit=1)
        if not obj:
            obj = self.create({})
        return obj.voir_action()


    def voir_action(self):
        for obj in self:
            return {
                'type'     : 'ir.actions.act_window',
                'name'     : obj.name,
                'res_model': self._name,
                'res_id'   : obj.id,
                'view_mode': 'form',
                'target'   : 'current',
            }


    def voir_um_action(self):
        for obj in self:
            return obj.um_id.acceder_um_action()


    def _verifier_droits(self):
        if not self.env.user.has_group('is_plastigray16.is_magasiniers_group'):
            raise ValidationError("Réintégrer en production réservé au groupe Magasiniers")


    def _verifier_etat(self, states):
        for obj in self:
            if obj.state not in states:
                raise ValidationError("Action impossible dans l'état « %s »"%dict(_STATE)[obj.state])


    #** Scan et saisie manuelle ***********************************************
    def on_barcode_scanned(self, barcode):
        # Onchange : le traitement se fait sur l'enregistrement en base, puis le formulaire est mis à jour
        origin = self._origin
        _logger.info("Réintégrer en production : scan %r sur %s (id=%s)", barcode, origin.name, origin.id)
        origin.traiter_code(barcode)
        for champ in _CHAMPS_FORMULAIRE:
            self[champ] = origin[champ]


    def valider_code_action(self):
        for obj in self:
            code = obj.code
            _logger.info("Réintégrer en production : saisie manuelle %r sur %s", code, obj.name)
            obj.code = False
            obj.traiter_code(code)


    def _executer(self, libelle, fonction, *args):
        """Exécute une opération (scan ou bouton). Les refus et les erreurs sont affichés dans l'alerte
        et le chatter, et l'opération est annulée (savepoint) sans perdre le message"""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                self._verifier_droits()
                message = fonction(*args)
            _logger.info("Réintégrer en production : %s : %s : %s", self.name, libelle, message)
            self.message_post(body="✅ %s : %s"%(libelle, message))
            self.write({'message': message, 'alerte': False})
        except UserError as e:
            _logger.info("Réintégrer en production : %s : %s : refus : %s", self.name, libelle, e.args[0])
            self.message_post(body="❌ %s : refusé : %s"%(libelle, e.args[0]))
            self.write({'message': False, 'alerte': "%s : %s"%(libelle, e.args[0])})
        except Exception as e:
            _logger.exception("Réintégrer en production : %s : %s : erreur", self.name, libelle)
            erreur = "Erreur : %s"%(e.args and e.args[0] or e)
            self.message_post(body="❌ %s : %s"%(libelle, erreur))
            self.write({'message': False, 'alerte': "%s : %s"%(libelle, erreur)})


    def traiter_code(self, code):
        self.ensure_one()
        code = (code or '').strip().upper()
        if code:
            self._executer("Scan %s"%code, self._traiter_code, code)


    def _traiter_code(self, code):
        """Scan d'une UM (M/G + n°), ou d'une UC (S + n°) seule dans son UM (pas d'étiquette UM imprimée pour une UM
        d'une seule UC) : UM contrôlée et mise dans la fiche (remplace l'UM scannée avant), rien n'est modifié avant la validation"""
        self._verifier_etat(['scan'])
        prefixe = code[:1]
        num     = code[1:]
        if prefixe not in ('M', 'G', 'S') or not num.isdigit():
            raise ValidationError("Code non reconnu : scannez une étiquette UM, ou UC si elle est seule dans son UM")
        if prefixe=='S':
            uc = self.env['is.galia.base.uc'].with_context(active_test=False).search([('num_eti','=',int(num))], order='active desc, id desc', limit=1)
            if not uc:
                raise ValidationError("UC non trouvée")
            if not uc.active:
                raise ValidationError("UC archivée")
            um = uc.um_id
            if len(um.uc_ids)>1:
                raise ValidationError("UC %s dans l'UM %s de %s UC : scannez l'étiquette UM"%(uc.num_eti, um.name, len(um.uc_ids)))
        else:
            um = self.env['is.galia.base.um'].with_context(active_test=False).search([('name','=',num)], order='active desc, id desc', limit=1)
            if not um:
                raise ValidationError("UM non trouvée")
        um.controler_reintegration_pi()
        self.write({
            'um_id'      : um.id,
            'location_id': um.location_id.id,
            'product_id' : um.uc_ids.product_id[:1].id,
            'nb_uc'      : len(um.uc_ids),
            'quantite'   : sum(um.uc_ids.mapped('qt_pieces')),
        })
        return "UM %s en %s : à réintégrer"%(um.name, um.location_id.name)


    #** Boutons ***************************************************************
    def reintegrer_action(self):
        for obj in self:
            obj._executer("Réintégrer en production", obj._reintegrer)


    def annuler_action(self):
        "Vide la fiche pour recommencer, sans rien modifier"
        for obj in self:
            obj._verifier_droits()
            obj._verifier_etat(['scan'])
            obj.write({
                'um_id'      : False,
                'location_id': False,
                'product_id' : False,
                'nb_uc'      : 0,
                'quantite'   : 0,
                'message'    : False,
                'alerte'     : False,
            })


    def abandonner_action(self):
        for obj in self:
            obj._verifier_droits()
            obj._verifier_etat(['scan'])
            obj.write({'state': 'annule', 'message': "Abandonné", 'alerte': False})


    def nouvelle_reintegration_action(self):
        return self.nouveau_action()


    #** Réintégration *********************************************************
    def _reintegrer(self):
        "UM et stock déplacés vers ATELIER, UM en attente du premier scan d'UC sur une presse (contrôles refaits : l'UM a pu changer depuis le scan)"
        self._verifier_etat(['scan'])
        if not self.um_id:
            raise ValidationError("Scannez l'UM à réintégrer")
        um = self.um_id.sudo()
        um.reintegrer_pi_production_action()
        um.message_post(body="Réintégration en production %s (application de scan)"%self.name)
        self.state = 'termine'
        return "UM %s réintégrée en production : %s UC, %s pcs déplacées de %s vers %s"%(
            um.name, self.nb_uc, self.quantite, self.location_id.name, um.location_id.name,
        )
