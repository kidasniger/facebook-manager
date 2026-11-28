#!/usr/bin/env python3
"""Publications récentes de la Page vers Firestore : alimente le fil et les stats de l'appli.

Lecture : les POSTS_LUS dernières publications (texte, date, réactions, commentaires, partages),
avec le jeton de Page, au plus toutes les INTERVALLE secondes par Page (Planning).
Écriture : users/{uid}/posts/{pageId}__{post} via la synchro groupée (pages_sync) ; une publication
inchangée n'est pas réécrite (empreinte), ce qui protège le quota gratuit d'écritures.
Module sans Firestore : envoyer(url) -> (status, payload) est injecté.
Dépôt PUBLIC : aucun texte, identifiant ni erreur n'est écrit dans les logs ; compteurs seulement.
"""
import urllib.parse

import pages_schema as sc

POSTS_LUS = 30
INTERVALLE = 6 * 3600
CHAMPS = ("message,story,created_time,shares,"
          "reactions.summary(true).limit(0),comments.summary(true).limit(0)")


def url_posts(graph, page_id, token, limite=POSTS_LUS):
    q = urllib.parse.urlencode({"fields": CHAMPS, "limit": int(limite), "access_token": token})
    return f"{graph}/{page_id}/posts?{q}"


def lire_posts(envoyer, graph, token, page_id, limite=POSTS_LUS):
    """Dernières publications. Renvoie (ok, [(post_id, champs)]) ; jamais d'exception."""
    try:
        statut, data = envoyer(url_posts(graph, page_id, token, limite))
    except Exception:
        return False, []
    if statut != 200 or not isinstance(data, dict):
        return False, []
    sortie = []
    for post in data.get("data") or []:
        if not isinstance(post, dict):
            continue
        identifiant = str(post.get("id") or "")
        try:
            sc._element(identifiant)
        except ValueError:
            continue
        sortie.append((identifiant, sc.champs_post(page_id, post)))
    return True, sortie[:limite]


def mettre_en_file(sync, uid, page_id, posts):
    """Met les publications en file ; renvoie le nombre de documents réellement changés."""
    nombre = 0
    for identifiant, champs in posts:
        try:
            chemin = sc.chemin_posts(uid, page_id, identifiant)
        except ValueError:
            continue
        if sync.ajouter(chemin, champs):
            nombre += 1
    return nombre


class Planning:
    """Quand relire les publications de chaque Page : au plus une fois toutes les `intervalle` secondes."""

    def __init__(self, intervalle=INTERVALLE):
        self.intervalle = intervalle
        self.derniere = {}

    def due(self, cle, maintenant):
        return maintenant - self.derniere.get(cle, float("-inf")) >= self.intervalle

    def marquer(self, cle, maintenant):
        self.derniere[cle] = maintenant
