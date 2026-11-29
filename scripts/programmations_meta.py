"""Synchronisation read-only et diagnostic des publications programmées depuis Meta."""
import datetime as dt
import urllib.parse

def actualiser(gm):
    if not gm.PAGE_ID or not gm.TOKEN or gm.USAGE["pct"] >= 75:
        return False
    fields = "id,message,created_time,scheduled_publish_time,attachments,permalink_url"
    params = urllib.parse.urlencode({"fields":fields,"limit":100,"access_token":gm.TOKEN})
    url = f"{gm.GRAPH}/{gm.PAGE_ID}/scheduled_posts?{params}"
    out=[]
    pages=0
    for _ in range(5):
        status, payload = gm.http(url)
        pages += 1
        if status != 200:
            err=(payload or {}).get("error",{})
            gm.log(f"Programmations Meta: lecture impossible HTTP {status}, code {err.get('code')}: {str(err.get('message',''))[:180]}")
            return False
        if not isinstance(payload,dict):
            gm.log("Programmations Meta: réponse API de type inattendu.")
            return False
        data=payload.get("data",[])
        if isinstance(data,list): out.extend(data)
        nxt=payload.get("paging",{}).get("next")
        if not nxt: break
        url=nxt
    normalized=[]
    sans_horaire=0
    for p in out:
        if not isinstance(p,dict) or not p.get("scheduled_publish_time"):
            sans_horaire += 1
            continue
        att=p.get("attachments") or {}
        media=[]
        for a in att.get("data",[]) if isinstance(att,dict) else []:
            typ=a.get("media_type") or a.get("type") or ""
            media.append({"type":typ,"url":a.get("url") or a.get("target",{}).get("url") or "",
                          "media":a.get("media") or {}, "title":a.get("title") or ""})
        normalized.append({"id":str(p.get("id","")),"message":p.get("message",""),
            "scheduled_publish_time":p.get("scheduled_publish_time"),
            "created_time":p.get("created_time",""),"attachments":media,
            "permalink_url":p.get("permalink_url",""),"source":"meta_business_suite",
            "status":"scheduled"})
    normalized.sort(key=lambda x:str(x["scheduled_publish_time"]))
    diag={"api_items":len(out),"kept":len(normalized),"missing_schedule":sans_horaire,
          "pages_read":pages,"fields_requested":fields.split(",")}
    cache={"updated":dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "source":"Meta Graph API","readonly":True,"diagnostic":diag,"posts":normalized}
    gm.log(f"Programmations Meta diagnostic: éléments API={len(out)}, conservés={len(normalized)}, sans date={sans_horaire}, pages={pages}.")
    gm.jsave(gm.P("inbox","programmations_meta.json"),cache)
    return True
