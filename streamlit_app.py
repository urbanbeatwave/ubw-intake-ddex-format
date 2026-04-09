import streamlit as st
import sys
import os
from pathlib import Path
from datetime import datetime
import zipfile
import io
import re

st.set_page_config(page_title="UBW Catalog Intake", page_icon="🎵", layout="centered")

st.markdown("""
<style>
    .stApp { background-color: #0f0f0f; }
    h1, h2, h3, p, label { color: #ffffff !important; }
    .title { font-size: 2rem; font-weight: 800; color: #ffffff; margin-bottom: 0; }
    .subtitle { color: #888888; font-size: 0.95rem; margin-top: 0; margin-bottom: 2rem; }
    .track-card { background: #1a1a1a; border: 1px solid #2a2a2a; border-radius: 10px; padding: 1rem 1.2rem; margin-bottom: 0.5rem; }
    .track-name { color: #ffffff; font-weight: 600; }
    .track-artist { color: #888888; font-size: 0.85rem; }
    .stButton > button { background-color: #E2B04A; color: #000000; font-weight: 700; border: none; border-radius: 8px; width: 100%; }
    .stButton > button:hover { background-color: #f0c060; }
    div[data-testid="stTextInput"] input { background-color: #1a1a1a; color: #ffffff; border: 1px solid #333333; border-radius: 8px; }
</style>
""", unsafe_allow_html=True)

st.markdown('<p class="title">🎵 Urban Beat Wave</p>', unsafe_allow_html=True)
st.markdown('<p class="subtitle">Standard DDEX Format Catalog Intake — metadata, cover art, WAV files</p>', unsafe_allow_html=True)
st.divider()

if "tracks" not in st.session_state:
    st.session_state.tracks = []

def extract_spotify_id(url):
    match = re.search(r'spotify\.com/track/([a-zA-Z0-9]+)', url)
    return match.group(1) if match else None

st.markdown("### Add Tracks")
tab1, tab2 = st.tabs(["🔗 Paste Spotify Link", "✏️ Type Title + Artist"])

with tab1:
    spotify_url = st.text_input("Spotify Track URL", placeholder="https://open.spotify.com/track/...", key="spotify_url")
    if st.button("＋ Add from Spotify Link"):
        track_id = extract_spotify_id(spotify_url.strip())
        if track_id:
            st.session_state.tracks.append({"spotify_id": track_id, "title": f"Spotify:{track_id}", "artist": ""})
            st.rerun()
        else:
            st.warning("Paste a valid Spotify track URL — e.g. https://open.spotify.com/track/7gn7d8uaTR5VfWii7T59lu")

with tab2:
    col1, col2 = st.columns(2)
    with col1:
        title_input = st.text_input("Song Title", placeholder="e.g. kiss me!", key="title_input")
    with col2:
        artist_input = st.text_input("Artist", placeholder="e.g. txtsu", key="artist_input")
    if st.button("＋ Add Track"):
        if title_input.strip() and artist_input.strip():
            st.session_state.tracks.append({"title": title_input.strip(), "artist": artist_input.strip(), "spotify_id": None})
            st.rerun()
        else:
            st.warning("Enter both a song title and artist name.")

if st.session_state.tracks:
    st.markdown(f"### Queue ({len(st.session_state.tracks)} track{'s' if len(st.session_state.tracks) != 1 else ''})")
    for i, t in enumerate(st.session_state.tracks):
        col_a, col_b = st.columns([5, 1])
        with col_a:
            display = t["title"] if not t["title"].startswith("Spotify:") else f"Spotify ID: {t.get('spotify_id')}"
            artist_display = t["artist"] if t["artist"] else "via Spotify URL"
            st.markdown(f"""<div class="track-card">
                <div class="track-name">{display}</div>
                <div class="track-artist">{artist_display}</div>
            </div>""", unsafe_allow_html=True)
        with col_b:
            if st.button("✕", key=f"remove_{i}"):
                st.session_state.tracks.pop(i)
                st.rerun()

    st.divider()
    skip_audio = st.checkbox("Skip WAV download (faster — metadata + cover art only)", value=True)

    if st.button("🚀 Run Intake", type="primary"):
        sys.path.insert(0, str(Path(__file__).parent))
        import intake as intake_module
        import importlib
        importlib.reload(intake_module)

        SP = intake_module.get_spotify()

        progress = st.progress(0)
        status = st.empty()
        results = []
        total = len(st.session_state.tracks)

        for i, t in enumerate(st.session_state.tracks):
            spotify_id = t.get("spotify_id")
            title = t["title"]
            artist = t["artist"]

            status.markdown(f"**[{i+1}/{total}]** Processing track {i+1}...")
            progress.progress(i / total)

            mb, sp, it, dc = {}, {}, {}, {}

            # If we have a direct Spotify ID, pull from that directly
            if spotify_id and SP:
                try:
                    track = SP.track(spotify_id)
                    album = track.get("album", {})
                    album_id = album.get("id", "")
                    upc = ""
                    if album_id:
                        try:
                            album_detail = SP.album(album_id)
                            upc = album_detail.get("external_ids", {}).get("upc", "")
                        except Exception:
                            pass
                    af = {}
                    try:
                        af_list = SP.audio_features([spotify_id])
                        if af_list and af_list[0]:
                            f = af_list[0]
                            key_map = {0:"C",1:"C#/Db",2:"D",3:"D#/Eb",4:"E",5:"F",6:"F#/Gb",7:"G",8:"G#/Ab",9:"A",10:"A#/Bb",11:"B"}
                            mode_map = {0:"Minor",1:"Major"}
                            af = {"bpm": round(f.get("tempo",0),1), "key": f"{key_map.get(f.get('key',-1),'?')} {mode_map.get(f.get('mode',-1),'')}'.strip()", "energy": round(f.get("energy",0),3)}
                    except Exception:
                        pass
                    artist_obj = track.get("artists",[{}])[0]
                    title = track.get("name", title)
                    artist = artist_obj.get("name", artist)
                    genres = []
                    try:
                        genres = SP.artist(artist_obj["id"]).get("genres", [])
                    except Exception:
                        pass
                    images = sorted(album.get("images",[]), key=lambda x: x.get("width",0), reverse=True)
                    art_url = images[0]["url"] if images else ""
                    isrc = track.get("external_ids",{}).get("isrc","")
                    sp = {"spotify_uri": track.get("uri",""), "spotify_id": spotify_id, "title": title, "artist": artist, "album": album.get("name",""), "release_date": album.get("release_date",""), "duration_ms": track.get("duration_ms",0), "duration": intake_module.ms_to_mmss(track.get("duration_ms",0)), "isrc": isrc, "upc": upc, "explicit": track.get("explicit",False), "art_url": art_url, "genres": " / ".join(genres), "popularity": track.get("popularity",0), **af}
                    mb = intake_module.search_musicbrainz(title, artist)
                    it = intake_module.search_itunes(title, artist)
                except Exception as e:
                    st.warning(f"Spotify direct lookup failed: {e}")
                    sp = intake_module.search_spotify(title, artist)
                    mb = intake_module.search_musicbrainz(title, artist)
                    it = intake_module.search_itunes(title, artist)
            else:
                mb = intake_module.search_musicbrainz(title, artist)
                sp = intake_module.search_spotify(title, artist)
                it = intake_module.search_itunes(title, artist)
                dc = intake_module.search_discogs(title, artist)

            meta = intake_module.merge(title, artist, mb, sp, it, dc)

            status.markdown(f"**[{i+1}/{total}]** Cover art: *{title}*")
            meta["cover_art_path"] = intake_module.download_cover_art(
                title, artist,
                art_url=meta.get("art_url",""),
                release_id=meta.get("release_id","")
            )

            if skip_audio:
                meta["wav_path"] = ""
                meta["audio_note"] = "Skipped"
            else:
                status.markdown(f"**[{i+1}/{total}]** Downloading audio: *{title}*")
                wav, note = intake_module.download_audio(title, artist)
                meta["wav_path"] = wav
                meta["audio_note"] = note

            results.append(meta)
            progress.progress((i + 1) / total)

        status.markdown("**📊 Compiling spreadsheet...**")
        xlsx_path = intake_module.compile_spreadsheet(results)
        progress.progress(1.0)
        status.empty()

        st.success(f"✅ Done! Processed {total} track{'s' if total != 1 else ''}.")

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(xlsx_path, xlsx_path.name)
            for img in Path("output/cover_art").glob("*"):
                zf.write(img, f"cover_art/{img.name}")
            if not skip_audio:
                for wav in Path("output/audio").glob("*.wav"):
                    zf.write(wav, f"audio/{wav.name}")
        zip_buffer.seek(0)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        st.download_button(label="⬇️ Download Everything (ZIP)", data=zip_buffer, file_name=f"UBW_Intake_{ts}.zip", mime="application/zip", use_container_width=True)
        with open(xlsx_path, "rb") as f:
            st.download_button(label="📊 Download Spreadsheet Only (.xlsx)", data=f.read(), file_name=xlsx_path.name, mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", use_container_width=True)

        st.markdown("### Results")
        for r in results:
            isrc = r.get("isrc") or "❌ Missing"
            upc = r.get("upc") or "❌ Missing"
            art = "✅" if r.get("cover_art_path") else "❌"
            wav = "✅" if r.get("wav_path") else ("⏭️ Skipped" if skip_audio else "❌")
            st.markdown(f"""<div class="track-card">
                <div class="track-name">{r.get('title')} — {r.get('artist')}</div>
                <div class="track-artist">ISRC: {isrc} &nbsp;|&nbsp; UPC: {upc} &nbsp;|&nbsp; Art: {art} &nbsp;|&nbsp; WAV: {wav}</div>
            </div>""", unsafe_allow_html=True)

        if st.button("🔄 Start New Intake"):
            st.session_state.tracks = []
            st.rerun()

else:
    st.markdown("""<div style="text-align:center; padding: 3rem; color: #444444;">
        <div style="font-size: 3rem;">🎵</div>
        <div style="margin-top: 1rem;">Add tracks above to get started</div>
    </div>""", unsafe_allow_html=True)

st.divider()
st.markdown('<p style="text-align:center; color:#444444; font-size:0.8rem;">Urban Beat Wave Catalog Intake — MusicBrainz + Spotify + iTunes + Discogs</p>', unsafe_allow_html=True)
