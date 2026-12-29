"""Bot Unit : suit les prix de plusieurs units. Fenêtre : python bot_unit.py | Sans fenêtre : python bot_unit.py --auto"""
import base64, json, os, queue, sys, threading, time, webbrowser
from urllib.parse import urlencode, quote_plus
from urllib.request import Request, urlopen

DOSSIER = os.path.dirname(os.path.abspath(__file__))
UNITS = os.path.join(DOSSIER, "units.json")          # units et prix max (peut aller sur GitHub)
CLES = os.path.join(DOSSIER, "bot_unit_cles.json")   # clés privées (NE PAS envoyer sur GitHub)
ETAT = os.path.join(DOSSIER, "bot_unit_etat.json")   # alertes déjà envoyées
MOTS_EXCLUS = ("plush", "poster", "account", "shirt")


def http_json(url, headers=None, data=None):
    h = {"User-Agent": "BotUnit/1.0", "Accept": "application/json"}
    h.update(headers or {})
    with urlopen(Request(url, data=data, headers=h), timeout=20) as r:
        return json.load(r)


def titre_ok(titre, unit):
    t = titre.lower()
    return all(m in t for m in unit.lower().split()) and not any(x in t for x in MOTS_EXCLUS)


def chercher_gameflip(unit):
    url = "https://production-gameflip.fingershock.com/api/v1/listing?" + urlencode(
        {"term": unit, "status": "onsale", "limit": 100})
    res = []
    for a in http_json(url).get("data") or []:
        if titre_ok(a.get("name", ""), unit) and a.get("price"):
            res.append((a["price"] / 100, "Gameflip", a["name"],
                        "https://gameflip.com/item/x/" + a["id"], ""))
    return res


def chercher_ebay(unit, cle, secret):
    auth = base64.b64encode(f"{cle}:{secret}".encode()).decode()
    jeton = http_json(
        "https://api.ebay.com/identity/v1/oauth2/token",
        {"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"},
        urlencode({"grant_type": "client_credentials",
                   "scope": "https://api.ebay.com/oauth/api_scope"}).encode())["access_token"]
    url = "https://api.ebay.com/buy/browse/v1/item_summary/search?" + urlencode(
        {"q": unit, "sort": "price", "limit": 100, "filter": "buyingOptions:{FIXED_PRICE}"})
    data = http_json(url, {"Authorization": "Bearer " + jeton, "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"})
    res = []
    for a in data.get("itemSummaries", []):
        if not titre_ok(a.get("title", ""), unit) or "price" not in a:
            continue
        port = 0.0
        options = a.get("shippingOptions") or [{}]
        port = float(options[0].get("shippingCost", {}).get("value", 0))
        note = "à vérifier (plusieurs choix)" if a.get("itemGroupHref") else ""
        res.append((float(a["price"]["value"]) + port, "eBay", a["title"], a["itemWebUrl"], note))
    return res


def lire_json(chemin, defaut):
    try:
        with open(chemin, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defaut


def ecrire_json(chemin, data):
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def reglages():
    c = lire_json(CLES, {})
    r = {k: os.environ.get(env) or c.get(k, "") for k, env in
            (("ntfy", "NTFY_TOPIC"), ("cle", "EBAY_ID"), ("secret", "EBAY_SECRET"))}
    r["ntfy"] = r["ntfy"] or "jexdexfexgexhex"  # sujet ntfy par défaut
    return r


def chercher_unit(nom, cfg):
    offres, erreurs = [], []
    sources = [("Gameflip", lambda: chercher_gameflip(nom))]
    if cfg["cle"] and cfg["secret"]:
        sources.append(("eBay", lambda: chercher_ebay(nom, cfg["cle"], cfg["secret"])))
    for site, fonction in sources:
        try:
            offres += fonction()
        except Exception as e:
            erreurs.append(f"{site} : {e}")
    return sorted(offres, key=lambda o: o[0]), erreurs


def alerter(unit, offres, cfg):
    """Prévient sur ntfy si la moins chère est sous le prix max et pas déjà signalée."""
    bonnes = [o for o in offres if o[0] <= unit["max"] and not o[4]]
    if not bonnes or not cfg["ntfy"]:
        return
    prix, site, _, lien, _ = bonnes[0]
    deja = lire_json(ETAT, {})
    if deja.get(unit["nom"]) == [lien, prix]:
        return
    texte = f"{unit['nom']} à {prix:.2f} $ sur {site}\n{lien}"
    urlopen(Request("https://ntfy.sh/" + cfg["ntfy"], data=texte.encode()), timeout=15)
    deja[unit["nom"]] = [lien, prix]
    ecrire_json(ETAT, deja)


def mode_auto():
    cfg = reglages()
    units = lire_json(UNITS, [])
    if not units:
        sys.exit("units.json est vide ou absent.")
    total_erreurs = 0
    for u in units:
        offres, erreurs = chercher_unit(u["nom"], cfg)
        print(u["nom"], "->", f"{offres[0][0]:.2f} $" if offres else "aucune offre", *erreurs)
        total_erreurs += len(erreurs)
        try:
            alerter(u, offres, cfg)
        except Exception as e:
            print("ntfy :", e)
            total_erreurs += 1
    if total_erreurs:
        sys.exit(1)  # GitHub affiche alors un échec au lieu de faire croire que tout va bien


FOND, CARTE, VERT, GRIS, BLANC = "#0f1117", "#1a1e29", "#7ee787", "#8b95ad", "#eef1fa"


def fenetre():
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Bot Unit")
    root.geometry("1040x640")
    root.configure(bg=FOND)
    units = lire_json(UNITS, [{"nom": "Grim Gardener", "max": 20}])
    resultats, manuelles, file = {}, {}, queue.Queue()
    liens, etat = {}, {"occupe": False, "timer": None}

    st = ttk.Style()
    st.theme_use("clam")
    st.configure("Treeview", background=CARTE, fieldbackground=CARTE, foreground=BLANC,
                 rowheight=32, borderwidth=0, font=("Segoe UI", 10))
    st.configure("Treeview.Heading", background=FOND, foreground=GRIS, relief="flat")
    st.map("Treeview", background=[("selected", "#34405c")])

    def label(p, texte, taille=10, couleur=GRIS):
        return tk.Label(p, text=texte, bg=p["bg"], fg=couleur, font=("Segoe UI", taille))

    def champ(p, var, largeur, cache=""):
        return tk.Entry(p, textvariable=var, width=largeur, bg="#262b3a", fg=BLANC,
                        insertbackground=BLANC, relief="flat", show=cache)

    def bouton(p, texte, action, fort=False):
        return tk.Button(p, text=texte, command=action, relief="flat", padx=12, pady=5, cursor="hand2",
                         bg=VERT if fort else "#2b3142", fg=FOND if fort else BLANC)

    gauche = tk.Frame(root, bg=CARTE, padx=14, pady=14)
    gauche.pack(side="left", fill="y")
    label(gauche, "🌱 Mes units", 15, VERT).pack(anchor="w")
    liste = tk.Listbox(gauche, width=28, bg=CARTE, fg=BLANC, selectbackground="#34405c",
                       relief="flat", highlightthickness=0, font=("Segoe UI", 11), exportselection=False)
    liste.pack(fill="y", expand=True, pady=8)
    nom_v, max_v = tk.StringVar(), tk.StringVar()
    label(gauche, "Nom de l'unit").pack(anchor="w")
    champ(gauche, nom_v, 28).pack(fill="x", ipady=4)
    label(gauche, "Prix max $").pack(anchor="w")
    champ(gauche, max_v, 28).pack(fill="x", ipady=4)

    droite = tk.Frame(root, bg=FOND, padx=16, pady=14)
    droite.pack(side="left", fill="both", expand=True)
    titre = label(droite, "", 18, BLANC)
    titre.pack(anchor="w")
    meilleur = label(droite, "", 12, VERT)
    meilleur.pack(anchor="w", pady=(0, 8))

    tab = ttk.Treeview(droite, columns=("prix", "site", "titre", "note"), show="headings")
    for c, n, l in (("prix", "Prix $", 80), ("site", "Site", 90), ("titre", "Annonce", 360), ("note", "Note", 150)):
        tab.heading(c, text=n)
        tab.column(c, width=l)
    tab.tag_configure("top", background="#1f4d2e")

    def choisie():
        sel = liste.curselection()
        return units[sel[0]] if sel else (units[0] if units else None)

    def afficher(*_):
        u = choisie()
        tab.delete(*tab.get_children())
        liens.clear()
        if not u:
            titre["text"], meilleur["text"] = "Ajoute une unit", ""
            return
        offres = sorted(resultats.get(u["nom"], []) + manuelles.get(u["nom"], []), key=lambda o: o[0])
        titre["text"] = u["nom"]
        meilleur["text"] = (f"Moins chère : {offres[0][0]:.2f} $ sur {offres[0][1]} (max {u['max']:.2f} $)"
                            if offres else "Pas encore d'offre")
        for rang, (prix, site, t, lien, note) in enumerate(offres):
            i = tab.insert("", "end", values=(f"{prix:.2f}", site, t, note), tags=("top",) if rang == 0 else ())
            liens[i] = lien

    def remplir(index=0):
        liste.delete(0, "end")
        for u in units:
            liste.insert("end", f"{u['nom']}  ≤ {u['max']:g} $")
        if units:
            liste.selection_set(min(index, len(units) - 1))
        afficher()

    def nombre(texte):
        return float(texte.replace(",", ".").replace("$", ""))

    def ajouter_unit():
        nom = nom_v.get().strip()
        try:
            maxi = nombre(max_v.get())
        except ValueError:
            info.set("Écris un prix max valide.")
            return
        if not nom:
            info.set("Écris le nom de l'unit.")
            return
        units[:] = [u for u in units if u["nom"].lower() != nom.lower()] + [{"nom": nom, "max": maxi}]
        ecrire_json(UNITS, units)
        remplir(len(units) - 1)

    def supprimer():
        u = choisie()
        if u:
            units.remove(u)
            ecrire_json(UNITS, units)
            remplir()

    bouton(gauche, "+ Ajouter / modifier", ajouter_unit, True).pack(fill="x", pady=(10, 4))
    bouton(gauche, "Supprimer", supprimer).pack(fill="x")

    def travail(copie, cfg):
        for u in copie:
            offres, erreurs = chercher_unit(u["nom"], cfg)
            try:
                alerter(u, offres, cfg)
            except Exception as e:
                erreurs.append(f"ntfy : {e}")
            file.put((u["nom"], offres, erreurs))
        file.put(None)

    def lancer():
        if etat["timer"]:
            root.after_cancel(etat["timer"])
            etat["timer"] = None
        if auto.get():
            etat["timer"] = root.after(600_000, lancer)
        if etat["occupe"] or not units:
            return
        etat["occupe"] = True
        info.set("Recherche en cours...")
        threading.Thread(target=travail, args=(list(units), reglages()), daemon=True).start()

    def lire():
        while not file.empty():
            r = file.get()
            if r is None:
                etat["occupe"] = False
                if info.get() == "Recherche en cours...":
                    info.set(time.strftime("Terminé à %H:%M") + ("" if reglages()["cle"] else " (eBay ignoré)"))
            else:
                resultats[r[0]] = r[1]
                if r[2]:
                    info.set(f"{r[0]} : " + " | ".join(r[2]))
                afficher()
        root.after(300, lire)

    def reglage():
        w = tk.Toplevel(root, bg=CARTE, padx=16, pady=16)
        w.title("Réglages")
        actuel, variables = lire_json(CLES, {}), {}
        for k, n in (("ntfy", "Sujet ntfy"), ("cle", "eBay App ID (facultatif)"), ("secret", "eBay Cert ID")):
            label(w, n).pack(anchor="w")
            variables[k] = tk.StringVar(value=actuel.get(k, ""))
            champ(w, variables[k], 44, "•" if k == "secret" else "").pack(ipady=4, pady=(0, 8))

        def sauver():
            ecrire_json(CLES, {k: v.get().strip() for k, v in variables.items()})
            w.destroy()
        bouton(w, "Enregistrer", sauver, True).pack(fill="x")

    def sites():
        u = choisie()
        if not u:
            return
        nom = u["nom"] + " Garden Tower Defense"
        webbrowser.open("https://www.ebay.com/sch/i.html?_sop=15&_nkw=" + quote_plus(nom))
        webbrowser.open("https://www.eldorado.gg/garden-tower-defense-units/i/268")
        for s in ("G2G", "ZeusX", "U7BUY"):
            webbrowser.open("https://www.google.com/search?q=" + quote_plus(f"{nom} {s}"))

    barre = tk.Frame(droite, bg=FOND)
    barre.pack(fill="x", pady=(0, 8))
    auto = tk.BooleanVar(value=True)
    bouton(barre, "🔍 Tout chercher", lancer, True).pack(side="left")
    bouton(barre, "Ouvrir les sites", sites).pack(side="left", padx=8)
    bouton(barre, "⚙ Réglages", reglage).pack(side="left")
    tk.Checkbutton(barre, text="Toutes les 10 min", variable=auto, command=lancer,
                   bg=FOND, fg=BLANC, selectcolor=CARTE).pack(side="right")

    info = tk.StringVar(value="Prêt.")
    tk.Label(droite, textvariable=info, bg=FOND, fg=GRIS, anchor="w", wraplength=700).pack(side="bottom", fill="x")
    ajout = tk.Frame(droite, bg=FOND)
    ajout.pack(side="bottom", fill="x", pady=8)
    ms, mp, ml = tk.StringVar(), tk.StringVar(), tk.StringVar()
    for n, v, l in (("Site", ms, 12), ("Prix $", mp, 7), ("Lien", ml, 30)):
        label(ajout, n).pack(side="left", padx=(0, 4))
        champ(ajout, v, l).pack(side="left", padx=(0, 10), ipady=4)

    def ajouter_prix():
        u = choisie()
        try:
            prix = nombre(mp.get())
        except ValueError:
            info.set("Prix invalide.")
            return
        if u:
            manuelles.setdefault(u["nom"], []).append((prix, ms.get() or "?", "Ajouté à la main", ml.get().strip(), ""))
            mp.set("")
            ml.set("")
            afficher()
    bouton(ajout, "+ Prix", ajouter_prix).pack(side="left")
    tab.pack(fill="both", expand=True)

    def ouvrir(_):
        for i in tab.selection():
            if liens[i].startswith("http"):
                webbrowser.open(liens[i])
    tab.bind("<Double-1>", ouvrir)
    liste.bind("<<ListboxSelect>>", afficher)
    remplir()
    lire()
    root.after(500, lancer)
    root.mainloop()


if __name__ == "__main__":
    mode_auto() if "--auto" in sys.argv else fenetre()
