import contextlib
import io
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import multi_runner as mr
import pages_budget as pb
import pages_schema as sc
import pages_sync as ps
import posts_page as pgp

UID, PAGE = "U1", "1234567"
GRAPH = "https://graph.exemple/v0"
CTX = SimpleNamespace(uid=UID, page_id=PAGE)


def post(identifiant, message="Bonjour", reactions=0, commentaires=0, partages=None):
    p = {"id": identifiant, "message": message, "created_time": "2026-11-01T10:00:00+0000",
         "reactions": {"summary": {"total_count": reactions}},
         "comments": {"summary": {"total_count": commentaires}}}
    if partages is not None:
        p["shares"] = {"count": partages}
    return p


class FauxFs:
    projet = "proj-test"

    def __init__(self):
        self.appels = []

    def commit(self, ecritures):
        self.appels.append(ecritures)
        return len(ecritures)

    def chemins(self):
        return [e["update"]["name"].split("/documents/", 1)[1] for lot in self.appels for e in lot]


class FauxSync:
    def __init__(self):
        self.docs = {}

    def ajouter(self, chemin, champs, supprimer=None, prioritaire=False):
        if self.docs.get(chemin) == champs:
            return False
        self.docs[chemin] = champs
        return True


class TestSchema(unittest.TestCase):
    def test_chemin(self):
        self.assertEqual(sc.chemin_posts(UID, PAGE, "1234567_89"), f"users/{UID}/posts/{PAGE}__1234567_89")

    def test_chemin_invalide(self):
        for args in ((UID, PAGE, "a b"), ("a/b", PAGE, "x1"), (UID, "12", "x1"), (UID, PAGE, "")):
            with self.assertRaises(ValueError):
                sc.chemin_posts(*args)

    def test_champs(self):
        c = sc.champs_post(PAGE, post("1234567_1", "Bonjour   le monde", 5, 2, 1))
        self.assertEqual((c["pageId"], c["texte"], c["reactions"], c["commentaires"], c["partages"]),
                         (PAGE, "Bonjour le monde", 5, 2, 1))
        self.assertIn("ts", c)

    def test_texte_tronque_et_repli_story(self):
        self.assertEqual(len(sc.champs_post(PAGE, {"message": "x" * 500})["texte"]), sc.LIMITE_POST_TEXTE)
        self.assertEqual(sc.champs_post(PAGE, {"story": "Histoire"})["texte"], "Histoire")

    def test_compteurs_invalides(self):
        c = sc.champs_post(PAGE, {"reactions": {"summary": {"total_count": -3}},
                                  "comments": {"summary": {"total_count": "abc"}},
                                  "shares": {"count": "x"}})
        self.assertEqual((c["reactions"], c["commentaires"], c["partages"]), (0, 0, 0))
        self.assertEqual(sc.champs_post(PAGE, None)["reactions"], 0)

    def test_aucune_donnee_en_plus(self):
        p = post("1234567_1")
        p["from"] = {"name": "Awa Secret", "id": "9999"}
        c = sc.champs_post(PAGE, p)
        self.assertEqual(set(c), {"pageId", "texte", "reactions", "commentaires", "partages", "ts"})
        self.assertNotIn("Secret", repr(c))


class TestLecture(unittest.TestCase):
    def test_lecture_ok(self):
        rep = {"data": [post("1234567_1", reactions=4), post("1234567_2")]}
        ok, posts = pgp.lire_posts(lambda url: (200, rep), GRAPH, "JETON", PAGE)
        self.assertTrue(ok)
        self.assertEqual([p[0] for p in posts], ["1234567_1", "1234567_2"])
        self.assertEqual(posts[0][1]["reactions"], 4)

    def test_identifiants_invalides_ignores(self):
        rep = {"data": [{"id": "a b"}, "x", {}, post("1234567_1")]}
        ok, posts = pgp.lire_posts(lambda url: (200, rep), GRAPH, "JETON", PAGE)
        self.assertEqual((ok, len(posts)), (True, 1))

    def test_limite(self):
        rep = {"data": [post(f"1234567_{n}") for n in range(1, 41)]}
        ok, posts = pgp.lire_posts(lambda url: (200, rep), GRAPH, "JETON", PAGE)
        self.assertEqual(len(posts), pgp.POSTS_LUS)

    def test_echecs(self):
        self.assertEqual(pgp.lire_posts(lambda url: (403, {}), GRAPH, "J", PAGE), (False, []))
        self.assertEqual(pgp.lire_posts(lambda url: (200, []), GRAPH, "J", PAGE), (False, []))
        self.assertEqual(pgp.lire_posts(lambda url: 1 / 0, GRAPH, "J", PAGE), (False, []))

    def test_url(self):
        u = pgp.url_posts(GRAPH, PAGE, "JETON")
        self.assertIn(f"/{PAGE}/posts?", u)
        self.assertIn("limit=30", u)
        self.assertIn("reactions.summary", u)
        self.assertIn("access_token=JETON", u)


class TestFile(unittest.TestCase):
    def posts(self, reactions=0):
        return [("1234567_1", sc.champs_post(PAGE, post("1234567_1", reactions=reactions))),
                ("1234567_2", sc.champs_post(PAGE, post("1234567_2")))]

    def test_inchange_non_reecrit(self):
        s = FauxSync()
        self.assertEqual(pgp.mettre_en_file(s, UID, PAGE, self.posts()), 2)
        self.assertEqual(pgp.mettre_en_file(s, UID, PAGE, self.posts()), 0)
        self.assertEqual(pgp.mettre_en_file(s, UID, PAGE, self.posts(reactions=3)), 1)
        self.assertIn(f"users/{UID}/posts/{PAGE}__1234567_1", s.docs)

    def test_identifiant_invalide_ignore(self):
        self.assertEqual(pgp.mettre_en_file(FauxSync(), UID, PAGE, [("a b", {})]), 0)

    def test_ecriture_groupee_sous_budget(self):
        fs, budget = FauxFs(), pb.BudgetEcritures()
        s = ps.Synchro(fs, budget)
        pgp.mettre_en_file(s, UID, PAGE, self.posts())
        self.assertEqual(s.vider()["envoyes"], 2)
        self.assertEqual(budget.utilise, 2)
        self.assertEqual(sorted(fs.chemins()),
                         [f"users/{UID}/posts/{PAGE}__1234567_1", f"users/{UID}/posts/{PAGE}__1234567_2"])
        pgp.mettre_en_file(s, UID, PAGE, self.posts())
        self.assertEqual(s.vider()["envoyes"], 0)


class TestPlanning(unittest.TestCase):
    def test_intervalle(self):
        p = pgp.Planning()
        self.assertTrue(p.due((UID, PAGE), 1000))
        p.marquer((UID, PAGE), 1000)
        self.assertFalse(p.due((UID, PAGE), 1100))
        self.assertTrue(p.due((UID, PAGE), 1000 + 6 * 3600))

    def test_pages_independantes(self):
        p = pgp.Planning()
        p.marquer((UID, PAGE), 1000)
        self.assertTrue(p.due((UID, "7654321"), 1001))


def faux_runner(sync, jetons=None):
    return SimpleNamespace(sync=sync, _now=lambda: 1000.0,
                           jetons={(UID, PAGE): "JETON"} if jetons is None else jetons,
                           posts_planning=pgp.Planning())


def faux_gm(reponse=None, bruit=False):
    reponse = reponse or (200, {"data": [post("1234567_1", reactions=2), post("1234567_2")]})
    appels = []

    def http(url):
        appels.append(url)
        if bruit:
            print("SECRET " + url)
        return reponse
    return SimpleNamespace(GRAPH=GRAPH, http=http, appels=appels)


class TestRunner(unittest.TestCase):
    def test_ecrit_les_posts(self):
        sync, gm = FauxSync(), faux_gm()
        bilan = mr.Runner.lire_posts(faux_runner(sync), gm, [CTX])
        self.assertEqual(bilan, {"pages": 1, "documents": 2, "echecs": 0})
        self.assertEqual(len(sync.docs), 2)

    def test_intervalle_6h(self):
        sync, gm = FauxSync(), faux_gm()
        r = faux_runner(sync)
        mr.Runner.lire_posts(r, gm, [CTX])
        self.assertEqual(mr.Runner.lire_posts(r, gm, [CTX])["pages"], 0)
        self.assertEqual(len(gm.appels), 1)
        r._now = lambda: 1000.0 + 6 * 3600
        bilan = mr.Runner.lire_posts(r, gm, [CTX])
        self.assertEqual((bilan["pages"], bilan["documents"]), (1, 0))

    def test_sans_synchro(self):
        gm = faux_gm()
        self.assertEqual(mr.Runner.lire_posts(faux_runner(None), gm, [CTX]),
                         {"pages": 0, "documents": 0, "echecs": 0})
        self.assertEqual(gm.appels, [])

    def test_sans_jeton(self):
        gm = faux_gm()
        bilan = mr.Runner.lire_posts(faux_runner(FauxSync(), jetons={}), gm, [CTX])
        self.assertEqual(bilan["pages"], 0)
        self.assertEqual(gm.appels, [])

    def test_echec_non_retente_avant_l_intervalle(self):
        sync, gm = FauxSync(), faux_gm(reponse=(500, {}))
        r = faux_runner(sync)
        self.assertEqual(mr.Runner.lire_posts(r, gm, [CTX]), {"pages": 0, "documents": 0, "echecs": 1})
        self.assertEqual(mr.Runner.lire_posts(r, gm, [CTX])["echecs"], 0)
        self.assertEqual(len(gm.appels), 1)
        self.assertEqual(sync.docs, {})

    def test_sortie_jetee_et_bilan_sans_donnees(self):
        tampon = io.StringIO()
        gm = faux_gm(bruit=True)
        with contextlib.redirect_stdout(tampon):
            bilan = mr.Runner.lire_posts(faux_runner(FauxSync()), gm, [CTX])
        self.assertEqual(tampon.getvalue(), "")
        self.assertEqual(set(bilan), {"pages", "documents", "echecs"})
        self.assertNotIn("JETON", repr(bilan))
        self.assertNotIn(PAGE, repr(bilan))


if __name__ == "__main__":
    unittest.main()
