# -*- coding: utf-8 -*-
from odoo import models, fields, tools # type: ignore


class is_analyse_rebut_of(models.Model):
    """OF déclarés avec le client, l'îlot et les coûts théoriques, pour les tableaux de bord (repris de Metabase)"""
    _name        = 'is.analyse.rebut.of'
    _description = "Analyse des rebuts par OF"
    _order       = 'heure_debut desc, id desc'
    _rec_name    = 'of_id'
    _auto        = False

    of_id               = fields.Many2one('is.of', 'OF', readonly=True)
    moule               = fields.Char('Moule', readonly=True)
    code_article        = fields.Char('Code article', readonly=True)
    client_id           = fields.Many2one('res.partner', 'Client', readonly=True)
    secteur_activite_id = fields.Many2one('is.secteur.activite', "Secteur d'activité", readonly=True)
    presse_id           = fields.Many2one('is.equipement', 'Equipement', readonly=True)
    ilot_id             = fields.Many2one('is.ilot', 'Ilot', readonly=True)
    heure_debut         = fields.Datetime('Heure de début de production', readonly=True)
    qt_theorique        = fields.Integer('Qt réalisée théorique', readonly=True)
    qt_declaree         = fields.Integer('Qt déclarée', readonly=True)
    qt_rebut_theo       = fields.Integer('Qt rebuts théorique', readonly=True)
    cout                = fields.Float('Coût article', digits=(12, 4), readonly=True, group_operator='avg')
    cout_rebut_theo     = fields.Float('Coût théorique des rebuts (€)', digits=(14, 2), readonly=True, help="Coût article x Qt rebuts théorique")
    tps_theorique       = fields.Float('Temps théorique (H)', digits=(14, 2), readonly=True, help="Qt déclarée x cycle gamme / 3600")


    def init(self):
        cr = self._cr
        tools.drop_view_if_exists(cr, 'is_analyse_rebut_of')
        cr.execute("""CREATE OR REPLACE VIEW is_analyse_rebut_of AS (
            SELECT
                o.id                   AS id,
                o.id                   AS of_id,
                o.moule                AS moule,
                o.code_article         AS code_article,
                pt.is_client_id        AS client_id,
                rp.is_secteur_activite AS secteur_activite_id,
                o.presse_id            AS presse_id,
                e.ilot_id              AS ilot_id,
                o.heure_debut          AS heure_debut,
                o.qt_theorique         AS qt_theorique,
                o.qt_declaree          AS qt_declaree,
                o.qt_rebut_theo        AS qt_rebut_theo,
                o.cout                 AS cout,
                COALESCE(o.cout, 0) * COALESCE(o.qt_rebut_theo, 0)             AS cout_rebut_theo,
                COALESCE(o.qt_declaree, 0) * COALESCE(o.cycle_gamme, 0) / 3600 AS tps_theorique
            FROM is_of o
            -- Un seul article par code (actif de préférence) : un OF ne doit jamais être compté 2 fois
            LEFT JOIN (
                SELECT DISTINCT ON (is_code) is_code, is_client_id
                FROM product_template
                WHERE is_code IS NOT NULL
                ORDER BY is_code, active DESC, id DESC
            ) pt ON pt.is_code = o.code_article
            LEFT JOIN res_partner   rp ON rp.id = pt.is_client_id
            LEFT JOIN is_equipement e  ON e.id  = o.presse_id
            WHERE o.qt_declaree IS NOT NULL
        )
        """)


class is_analyse_rebut_declaration(models.Model):
    """Rebuts déclarés avec un défaut, valorisés au coût de l'OF, pour les tableaux de bord (repris de Metabase)"""
    _name        = 'is.analyse.rebut.declaration'
    _description = "Analyse des rebuts déclarés par défaut"
    _order       = 'date_heure desc, id desc'
    _rec_name    = 'of_id'
    _auto        = False

    date_heure  = fields.Datetime('Date déclaration', readonly=True)
    of_id       = fields.Many2one('is.of', 'OF', readonly=True)
    moule       = fields.Char('Moule', readonly=True)
    presse_id   = fields.Many2one('is.equipement', 'Equipement', readonly=True)
    heure_debut = fields.Datetime('Heure de début de production', readonly=True)
    defaut_id   = fields.Many2one('is.type.defaut', 'Type de défaut', readonly=True)
    qt_rebut    = fields.Integer('Qt rebut', readonly=True)
    cout_rebut  = fields.Float('Coût des rebuts (€)', digits=(14, 2), readonly=True, help="Qt rebut x coût article de l'OF")


    def init(self):
        cr = self._cr
        tools.drop_view_if_exists(cr, 'is_analyse_rebut_declaration')
        cr.execute("""CREATE OR REPLACE VIEW is_analyse_rebut_declaration AS (
            SELECT
                d.id          AS id,
                d.name        AS date_heure,
                d.of_id       AS of_id,
                o.moule       AS moule,
                o.presse_id   AS presse_id,
                o.heure_debut AS heure_debut,
                d.defaut_id   AS defaut_id,
                d.qt_rebut    AS qt_rebut,
                COALESCE(d.qt_rebut, 0) * COALESCE(o.cout, 0) AS cout_rebut
            FROM is_of_declaration d
            INNER JOIN is_of o ON o.id = d.of_id
            WHERE d.defaut_id IS NOT NULL
        )
        """)
