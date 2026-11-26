import requests
import endpoints
import helper
import json
from traceback import print_exc
import re

# Persistent session with connection pooling for ultra-fast requests
SESSION = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=25, pool_maxsize=25)
SESSION.mount('https://', adapter)
SESSION.mount('http://', adapter)


def search_for_song(query, lyrics=False, songdata=True):
    if query.startswith('http') and 'saavn.com' in query:
        id = get_song_id(query)
        return get_song(id, lyrics)

    search_base_url = endpoints.search_base_url + requests.utils.quote(query)
    try:
        res = SESSION.get(search_base_url, timeout=5)
        text = res.text.encode().decode('unicode-escape')
        pattern = r'\(From "([^"]+)"\)'
        response = json.loads(re.sub(pattern, r"(From '\1')", text))
        song_response = response.get('songs', {}).get('data', [])
    except Exception:
        return []

    if not songdata or not song_response:
        return song_response

    ids = [s['id'] for s in song_response if 'id' in s]
    if not ids:
        return []

    # Batch-fetch all song details concurrently in ONE single HTTP request
    try:
        batch_url = endpoints.song_details_base_url + ','.join(ids)
        b_res = SESSION.get(batch_url, timeout=5)
        b_data = json.loads(b_res.text.encode().decode('unicode-escape'))
        songs = []
        for s_id in ids:
            if s_id in b_data:
                song_data = helper.format_song(b_data[s_id], lyrics)
                if song_data:
                    songs.append(song_data)
        if songs:
            return songs
    except Exception:
        pass

    # Fallback to sequential get_song if batch fails
    songs = []
    for s_id in ids:
        song_data = get_song(s_id, lyrics)
        if song_data:
            songs.append(song_data)
    return songs


def get_song(id, lyrics=False):
    try:
        song_details_base_url = endpoints.song_details_base_url + id
        song_response = SESSION.get(song_details_base_url, timeout=5).text.encode().decode('unicode-escape')
        song_response = json.loads(song_response)
        song_data = helper.format_song(song_response[id], lyrics)
        if song_data:
            return song_data
    except Exception:
        return None


def get_song_id(url):
    res = SESSION.get(url, data=[('bitrate', '320')], timeout=5)
    try:
        return (res.text.split('"pid":"'))[1].split('","')[0]
    except IndexError:
        return res.text.split('"song":{"type":"')[1].split('","image":')[0].split('"id":"')[-1]


def get_album(album_id, lyrics=False):
    try:
        response = SESSION.get(endpoints.album_details_base_url + album_id, timeout=5)
        if response.status_code == 200:
            songs_json = response.text.encode().decode('unicode-escape')
            songs_json = json.loads(songs_json)
            return helper.format_album(songs_json, lyrics)
    except Exception as e:
        print(e)
        return None


def get_album_id(input_url):
    res = SESSION.get(input_url, timeout=5)
    try:
        return res.text.split('"album_id":"')[1].split('"')[0]
    except IndexError:
        return res.text.split('"page_id","')[1].split('","')[0]


def get_playlist(listId, lyrics=False):
    try:
        response = SESSION.get(endpoints.playlist_details_base_url + listId, timeout=5)
        if response.status_code == 200:
            songs_json = response.text.encode().decode('unicode-escape')
            songs_json = json.loads(songs_json)
            return helper.format_playlist(songs_json, lyrics)
        return None
    except Exception:
        print_exc()
        return None


def get_playlist_id(input_url):
    res = SESSION.get(input_url, timeout=5).text
    try:
        return res.split('"type":"playlist","id":"')[1].split('"')[0]
    except IndexError:
        return res.split('"page_id","')[1].split('","')[0]


def get_lyrics(id):
    url = endpoints.lyrics_base_url + id
    lyrics_json = SESSION.get(url, timeout=5).text
    lyrics_text = json.loads(lyrics_json)
    return lyrics_text.get('lyrics')
