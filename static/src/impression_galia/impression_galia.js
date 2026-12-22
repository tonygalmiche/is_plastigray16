/** @odoo-module **/

import { registry } from "@web/core/registry";

/**
 * Menu « Imprimer étiquettes GALIA » : ouvre une nouvelle impression (vue formulaire),
 * avec la liste des impressions accessible par le fil d'Ariane.
 * Avec view_mode "form,tree", Odoo 16 ne propose aucun accès à la liste depuis le formulaire.
 */
async function impressionGaliaNouvelle(env) {
    await env.services.action.doAction("is_plastigray16.is_impression_galia_action", {
        viewType: "form",
        clearBreadcrumbs: true,
    });
}

registry.category("actions").add("is_impression_galia_nouvelle", impressionGaliaNouvelle);
