import os, re, json, time, logging, hashlib, subprocess, argparse, csv
from pathlib import Path
from datetime import datetime
import requests
import musicbrainzngs
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials
from PIL import Image
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from dotenv import load_dotenv
load_dotenv()
OUTPUT_DIR = Path("output")
COVER_DIR  = OUTPUT_DIR / "cover_art"
AUDIO_DIR  = OUTPUT_DIR / "audio"
for d in [OUTPUT_DIR, COVER_DIR, AUDIO_DIR, Path("logs")]:
    d.mkdir(parents=True, exist_ok=True)
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s", handlers=[logging.StreamHandler(), logging.FileHandler("logs/intake.log", mode="a")])
log = logging.getLogger("ubw")
musicbrainzngs.set_useragent("UrbanBeatWave-Intake", "4.0", os.getenv("MB_CONTACT_EMAIL", "catalog@urbanbeatwave.com"))
KEY_MAP  = {0:"C",1:"C#/Db",2:"D",3:"D#/Eb",4:"E",5:"F",6:"F#/Gb",7:"G",8:"G#/Ab",9:"A",10:"A#/Bb",11:"B"}
MODE_MAP = {0:"Minor",1:"Major"}
HEADERS  = {"User-Agent": "UrbanBeatWave-Intake/4.0"}
def safe_filename(text, max_len=60):
    text = re.sub(r'[\\/*?:"<>|]', "", str(text))
    return re.sub(r"\s+", "_", text.strip())[:max_len]
def ms_to_mmss(ms):
    if not ms: return ""
    s = int(ms) // 1000
    return f"{s // 60}:{s % 60:02d}"
def get_spotify():
    cid = os.getenv("SPOTIFY_CLIENT_ID",""); secret = os.getenv("SPOTIFY_CLIENT_SECRET","")
    if not cid or not secret or cid.startswith("your_"): return None
    try: return spotipy.Spotify(auth_manager=SpotifyClientCredentials(client_id=cid, client_secret=secret))
    except Exception as e: log.error(f"Spotify init: {e}"); return None
SP = get_spotify()
def search_musicbrainz(title, artist):
    log.info(f"MusicBrainz: '{title}' – '{artist}'")
    try:
        time.sleep(1.1)
        result = musicbrainzngs.search_recordings(recording=title, artist=artist, limit=5)
        recs = result.get("recording-list", [])
        if not recs: return {}
        rec = max(recs, key=lambda r: int(r.get("ext:score", 0)))
        isrc_list = rec.get("isrc-list", [])
        duration_ms = int(rec.get("length", 0) or 0)
        releases = rec.get("release-list", [])
        release = releases[0] if releases else {}
        release_id = release.get("id", "")
        upc, labels, catno = "", [], ""
        if release_id:
            try:
                time.sleep(1.1)
                rd = musicbrainzngs.get_release_by_id(release_id, includes=["labels"])
                rel = rd.get("release", {})
                upc = rel.get("barcode", "")
                linfo = rel.get("label-info-list", [])
                labels = [li.get("label", {}).get("name", "") for li in linfo if li.get("label")]
                if linfo: catno = linfo[0].get("catalog-number", "")
            except Exception as e: log.warning(f"MB release detail: {e}")
        artist_credit = rec.get("artist-credit", [])
        credited = artist
        if artist_credit and isinstance(artist_credit[0], dict):
            credited = artist_credit[0].get("artist", {}).get("name", artist)
        return {"mbid":rec.get("id",""),"release_id":release_id,"title":rec.get("title",title),"artist":credited,"album":release.get("title",""),"isrc":isrc_list[0] if isrc_list else "","isrc_all":isrc_list,"upc":upc,"catno":catno,"duration_ms":duration_ms,"duration":ms_to_mmss(duration_ms),"release_date":release.get("date",""),"labels":" / ".join(labels),"mb_score":rec.get("ext:score","")}
    except Exception as e: log.error(f"MusicBrainz error: {e}"); return {}
def search_spotify(title, artist):
    if not SP: return {}
    log.info(f"Spotify: '{title}' – '{artist}'")
    try:
        results = SP.search(q=f"track:{title} artist:{artist}", type="track", limit=3)
        items = results.get("tracks", {}).get("items", [])
        if not items: return {}
        track = items[0]; track_id = track["id"]; album = track.get("album", {})
        upc = ""
        album_id = album.get("id", "")
        if album_id:
            try:
                album_detail = SP.album(album_id)
                upc = album_detail.get("external_ids", {}).get("upc", "")
            except Exception as e: log.warning(f"Spotify album detail: {e}")
        bpm, key, energy, danceability, time_sig = "", "", "", "", ""
        try:
            af = SP.audio_features([track_id])
            if af and af[0]:
                f = af[0]
                bpm = round(f.get("tempo",0),1); key = f"{KEY_MAP.get(f.get('key',-1),'?')} {MODE_MAP.get(f.get('mode',-1),'')}'.strip()"
                energy = round(f.get("energy",0),3); danceability = round(f.get("danceability",0),3); time_sig = f.get("time_signature",4)
        except Exception as fe: log.warning(f"Audio features: {fe}")
        artist_obj = track.get("artists",[{}])[0]
        genres = []
        try: genres = SP.artist(artist_obj["id"]).get("genres",[])
        except Exception: pass
        images = sorted(album.get("images",[]), key=lambda x: x.get("width",0), reverse=True)
        art_url = images[0]["url"] if images else ""
        return {"spotify_uri":track.get("uri",""),"spotify_id":track_id,"title":track.get("name",title),"artist":artist_obj.get("name",artist),"album":album.get("name",""),"release_date":album.get("release_date",""),"duration_ms":track.get("duration_ms",0),"duration":ms_to_mmss(track.get("duration_ms",0)),"isrc":track.get("external_ids",{}).get("isrc",""),"upc":upc,"explicit":track.get("explicit",False),"preview_url":track.get("preview_url") or "","art_url":art_url,"genres":" / ".join(genres),"popularity":track.get("popularity",0),"bpm":bpm,"key":key,"energy":energy,"danceability":danceability,"time_sig":time_sig}
    except Exception as e: log.error(f"Spotify error: {e}"); return {}
def search_itunes(title, artist):
    log.info(f"iTunes: '{title}' – '{artist}'")
    try:
        params = {"term": f"{title} {artist}", "media": "music", "entity": "song", "limit": 5}
        resp = requests.get("https://itunes.apple.com/search", params=params, timeout=10, headers=HEADERS)
        resp.raise_for_status()
        results = resp.json().get("results", [])
        if not results: return {}
        match = next((r for r in results if title.lower() in r.get("trackName","").lower() and artist.lower() in r.get("artistName","").lower()), results[0])
        upc = ""; cid = match.get("collectionId","")
        if cid:
            try:
                lk = requests.get(f"https://itunes.apple.com/lookup?id={cid}&entity=album", timeout=10, headers=HEADERS)
                for lr in lk.json().get("results",[]):
                    if lr.get("wrapperType") == "collection": upc = str(lr.get("upc","")); break
            except Exception: pass
        return {"title":match.get("trackName",title),"artist":match.get("artistName",artist),"album":match.get("collectionName",""),"release_date":match.get("releaseDate","")[:10],"genre":match.get("primaryGenreName",""),"duration_ms":match.get("trackTimeMillis",0),"duration":ms_to_mmss(match.get("trackTimeMillis",0)),"explicit":match.get("trackExplicitness","")=="explicit","art_url":match.get("artworkUrl100","").replace("100x100","3000x3000"),"upc":upc,"preview_url":match.get("previewUrl","")}
    except Exception as e: log.error(f"iTunes error: {e}"); return {}
def search_discogs(title, artist):
    token = os.getenv("DISCOGS_TOKEN","")
    if not token or token.startswith("your_"): return {}
    try:
        dh = {**HEADERS, "Authorization": f"Discogs token={token}"}
        resp = requests.get("https://api.discogs.com/database/search", params={"q":f"{title} {artist}","type":"release","per_page":5}, headers=dh, timeout=10)
        results = resp.json().get("results",[])
        if not results: return {}
        rid = results[0].get("id",""); upc, label, catno = "", "", ""
        if rid:
            time.sleep(1.0)
            d = requests.get(f"https://api.discogs.com/releases/{rid}", headers=dh, timeout=10).json()
            for ident in d.get("identifiers",[]):
                if ident.get("type","").lower() in ["barcode","upc"]: upc = ident.get("value","").replace(" ",""); break
            lbls = d.get("labels",[])
            if lbls: label = lbls[0].get("name",""); catno = lbls[0].get("catno","")
        return {"upc":upc,"label":label,"catno":catno}
    except Exception as e: log.error(f"Discogs error: {e}"); return {}
def merge(title, artist, mb, sp, it, dc):
    flags = []
    isrc = mb.get("isrc") or sp.get("isrc") or ""
    if not isrc: flags.append("ISRC missing")
    upc = sp.get("upc") or mb.get("upc") or it.get("upc") or dc.get("upc") or ""
    if not upc: flags.append("UPC missing")
    label = mb.get("labels") or dc.get("label") or ""
    catno = mb.get("catno") or dc.get("catno") or ""
    bpm = sp.get("bpm") or ""
    key = sp.get("key") or ""
    if not bpm: flags.append("BPM unavailable — Spotify credentials needed")
    genre = sp.get("genres") or it.get("genre") or ""
    album = sp.get("album") or mb.get("album") or it.get("album") or ""
    release_date = sp.get("release_date") or mb.get("release_date") or it.get("release_date") or ""
    duration = mb.get("duration") or sp.get("duration") or it.get("duration") or ""
    duration_ms = mb.get("duration_ms") or sp.get("duration_ms") or it.get("duration_ms") or 0
    art_url = it.get("art_url") or sp.get("art_url") or ""
    release_id = mb.get("release_id") or ""
    mbid = mb.get("mbid") or ""
    spotify_uri = sp.get("spotify_uri") or ""
    explicit = "Yes" if (sp.get("explicit") or it.get("explicit")) else "No"
    sources = []
    if mb: sources.append("MusicBrainz")
    if sp: sources.append("Spotify")
    if it: sources.append("iTunes")
    if dc: sources.append("Discogs")
    if mb.get("mb_score") and int(mb.get("mb_score",100)) < 75: flags.append(f"Low MB confidence ({mb.get('mb_score')}%)")
    return {"title":sp.get("title") or mb.get("title") or it.get("title") or title,"artist":sp.get("artist") or mb.get("artist") or it.get("artist") or artist,"album":album,"isrc":isrc,"upc":upc,"catno":catno,"duration":duration,"bpm":bpm,"key":key,"genre":genre,"release_date":release_date,"label":label,"explicit":explicit,"mbid":mbid,"spotify_uri":spotify_uri,"art_url":art_url,"release_id":release_id,"metadata_source":" + ".join(sources) or "Not found","flags":" | ".join(flags),"energy":sp.get("energy",""),"popularity":sp.get("popularity","")}
def download_cover_art(title, artist, art_url="", release_id=""):
    safe = safe_filename(f"{artist}_{title}")
    if art_url:
        url_hash = hashlib.md5(art_url.encode()).hexdigest()[:8]
        dest = COVER_DIR / f"{safe}_{url_hash}.jpg"
        if dest.exists(): return str(dest)
        try:
            resp = requests.get(art_url, timeout=20, headers=HEADERS)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
            img = Image.open(dest)
            log.info(f"Cover art: {dest} ({img.width}x{img.height})")
            return str(dest)
        except Exception as e: log.warning(f"Art URL failed: {e}")
    if release_id:
        for size in ["3000","1200","500"]:
            try:
                time.sleep(1.1)
                resp = requests.get(f"https://coverartarchive.org/release/{release_id}/front-{size}", timeout=20, allow_redirects=True, headers=HEADERS)
                if resp.status_code == 200:
                    dest = COVER_DIR / f"{safe}_caa.jpg"
                    dest.write_bytes(resp.content)
                    return str(dest)
            except Exception: continue
    return ""
def download_audio(title, artist):
    safe = safe_filename(f"{artist}_{title}")
    wav_out = AUDIO_DIR / f"{safe}.wav"
    if wav_out.exists(): return str(wav_out), ""
    try:
        subprocess.run(["yt-dlp","--version"], capture_output=True, check=True)
        subprocess.run(["ffmpeg","-version"], capture_output=True, check=True)
    except Exception: return "", "yt-dlp or ffmpeg not installed"
    tmp = AUDIO_DIR / f"{safe}_tmp.%(ext)s"
    try:
        subprocess.run(["yt-dlp",f"ytsearch1:{title} {artist} official audio","-x","--audio-format","mp3","--audio-quality","0","-o",str(tmp),"--no-playlist","--quiet","--no-warnings"], check=True, timeout=120)
        mp3s = list(AUDIO_DIR.glob(f"{safe}_tmp.*"))
        if not mp3s: return "", "Download failed"
        subprocess.run(["ffmpeg","-i",str(mp3s[0]),"-acodec","pcm_s16le","-ar","44100","-ac","2",str(wav_out),"-y","-loglevel","error"], check=True, timeout=120)
        mp3s[0].unlink(missing_ok=True)
        return str(wav_out), ""
    except Exception as e: return "", str(e)
COLUMNS = [("Song Title","title",28),("Artist","artist",22),("Album / Release","album",28),("ISRC","isrc",20),("UPC","upc",16),("Cat No.","catno",14),("Duration","duration",12),("BPM","bpm",10),("Key","key",14),("Genre","genre",25),("Release Date","release_date",14),("Label","label",22),("Explicit","explicit",10),("MBID","mbid",36),("Spotify URI","spotify_uri",36),("Cover Art Path","cover_art_path",45),("Cover Art Size","cover_art_size",16),("WAV File Path","wav_path",45),("Audio Note","audio_note",30),("Metadata Source","metadata_source",30),("Energy","energy",10),("Popularity","popularity",12),("P Line","p_line",25),("C Line","c_line",25),("Ownership %","ownership_pct",14),("Proposed Splits","proposed_splits",25),("Sync Ready","sync_ready",12),("Territories","territories",20),("Flags / Notes","flags",50)]
def img_size(path):
    if not path or not Path(path).exists(): return ""
    try: img = Image.open(path); return f"{img.width}x{img.height}"
    except Exception: return ""
def compile_spreadsheet(records):
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"UBW_DDEX_Intake_{ts}.xlsx"
    rows = []
    for r in records:
        rows.append({"title":r.get("title",""),"artist":r.get("artist",""),"album":r.get("album",""),"isrc":r.get("isrc",""),"upc":r.get("upc",""),"catno":r.get("catno",""),"duration":r.get("duration",""),"bpm":r.get("bpm",""),"key":r.get("key",""),"genre":r.get("genre",""),"release_date":r.get("release_date",""),"label":r.get("label",""),"explicit":r.get("explicit",""),"mbid":r.get("mbid",""),"spotify_uri":r.get("spotify_uri",""),"cover_art_path":r.get("cover_art_path",""),"cover_art_size":img_size(r.get("cover_art_path","")),"wav_path":r.get("wav_path",""),"audio_note":r.get("audio_note",""),"metadata_source":r.get("metadata_source",""),"energy":r.get("energy",""),"popularity":r.get("popularity",""),"p_line":"","c_line":"","ownership_pct":"","proposed_splits":"","sync_ready":"TBD","territories":"Worldwide","flags":r.get("flags","")})
    df = pd.DataFrame(rows, columns=[c[1] for c in COLUMNS])
    df.to_excel(out_path, index=False, sheet_name="DDEX Intake")
    wb = load_workbook(out_path); ws = wb.active; ws.title = "DDEX Intake"
    thin = Side(style="thin", color="CCCCCC")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    for col_idx,(label,_,width) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=col_idx)
        cell.value = label; cell.font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
        cell.fill = PatternFill("solid", fgColor="1A1A2E"); cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border; ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 30
    for row_idx,record in enumerate(rows, start=2):
        no_isrc = not record.get("isrc"); has_flag = bool(record.get("flags")); alt = (row_idx % 2 == 0)
        for col_idx,(_,field,_) in enumerate(COLUMNS, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=record.get(field,""))
            cell.font = Font(name="Arial", size=9); cell.alignment = Alignment(vertical="top", wrap_text=True); cell.border = border
            if no_isrc: cell.fill = PatternFill("solid", fgColor="FFEDED")
            elif has_flag: cell.fill = PatternFill("solid", fgColor="FFF3CD")
            elif alt: cell.fill = PatternFill("solid", fgColor="F4F6FF")
        ws.row_dimensions[row_idx].height = 18
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    wb.save(out_path); log.info(f"Saved: {out_path}"); return out_path
