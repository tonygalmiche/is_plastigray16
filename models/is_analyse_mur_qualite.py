# -*- coding: utf-8 -*-
from odoo import models, fields, tools # type: ignore


class is_analyse_mur_qualite(models.Model):
    """Saisies du mur qualité avec la gamme et les coûts, pour les tableaux de bord (repris de Metabase)"""
    _name        = 'is.analyse.mur.qualite'
    _description = "Analyse du mur qualité"
    _order       = 'date_saisie desc, id desc'
    _rec_name    = 'saisie_id'
    _auto        = False

    saisie_id            = fields.Many2one('is.ctrl100.defaut', 'Saisie', readonly=True)
    gamme_id             = fields.Many2one('is.ctrl100.gamme.mur.qualite', 'Gamme', readonly=True)
    type_gamme           = fields.Selection([
                                ("qualification_process", "Qualification Process"),
                                ("securisation"         , "Sécurisation"),
                                ("permanente"           , "Gamme permanente"),
                                ("reprise"              , "Reprise"),
                            ], "Type de gamme", readonly=True)
    moule_dossierf       = fields.Char("Moule / Dossier F", readonly=True)
    date_saisie          = fields.Date("Date saisie", readonly=True)
    nb_pieces_controlees = fields.Integer("Pièces contrôlées", readonly=True)
    nb_rebuts            = fields.Integer("Rebuts", readonly=True)
    tps_passe            = fields.Float("Temps passé (H)", digits=(14, 2), readonly=True)
    cout_rebuts          = fields.Float("Coût des rebuts (€)", digits=(14, 2), readonly=True, help="Rebuts x coût actualisé de la gamme")
    cout_heures          = fields.Float("Coût des heures (€)", digits=(14, 2), readonly=True, help="Temps passé x coût horaire de la gamme")
    cout_total           = fields.Float("Coût total (€)", digits=(14, 2), readonly=True)


    def init(self):
        cr = self._cr
        tools.drop_view_if_exists(cr, 'is_analyse_mur_qualite')
        cr.execute("""CREATE OR REPLACE VIEW is_analyse_mur_qualite AS (
            SELECT
                d.id                   AS id,
                d.id                   AS saisie_id,
                d.gamme_id             AS gamme_id,
                g.type_gamme           AS type_gamme,
                d.moule_dossierf       AS moule_dossierf,
                d.date_saisie          AS date_saisie,
                d.nb_pieces_controlees AS nb_pieces_controlees,
                d.nb_rebuts            AS nb_rebuts,
                d.tps_passe            AS tps_passe,
                COALESCE(g.cout_actualise, 0) * COALESCE(d.nb_rebuts, 0)    AS cout_rebuts,
                COALESCE(g.cout_ctrl_qualite, 0) * COALESCE(d.tps_passe, 0) AS cout_heures,
                COALESCE(g.cout_actualise, 0) * COALESCE(d.nb_rebuts, 0)
                    + COALESCE(g.cout_ctrl_qualite, 0) * COALESCE(d.tps_passe, 0) AS cout_total
            FROM is_ctrl100_defaut d
            LEFT JOIN is_ctrl100_gamme_mur_qualite g ON g.id = d.gamme_id
        )
        """)
