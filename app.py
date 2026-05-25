from flask import Flask, request, jsonify, render_template_string, send_file
import os
import requests
from bs4 import BeautifulSoup
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

app = Flask(__name__)

BASE_URL = "https://covsite1.progrentis.com/Cuentas/Estudiantes.aspx"
PASSWORD_FIJA = "1234567"

session = requests.Session()

def get_tokens(html):
    soup = BeautifulSoup(html, 'html.parser')
    def val(name):
        tag = soup.find('input', {'name': name})
        return tag['value'] if tag else ''
    return {
        '__VIEWSTATE':          val('__VIEWSTATE'),
        '__VIEWSTATEGENERATOR': val('__VIEWSTATEGENERATOR'),
        '__EVENTVALIDATION':    val('__EVENTVALIDATION'),
        '__EVENTTARGET':        '',
        '__EVENTARGUMENT':      '',
    }

def get_form_fields(html):
    soup = BeautifulSoup(html, 'html.parser')
    fields = {}
    for tag in soup.select('input[name]'):
        input_type = (tag.get('type') or '').lower()
        if input_type in ('submit', 'button', 'image', 'file'):
            continue
        if input_type == 'checkbox' and not tag.has_attr('checked'):
            continue
        fields[tag['name']] = tag.get('value', 'on' if input_type == 'checkbox' else '')
    for tag in soup.select('select[name]'):
        selected = tag.find('option', selected=True) or tag.find('option')
        fields[tag['name']] = selected.get('value', '') if selected else ''
    for tag in soup.select('textarea[name]'):
        fields[tag['name']] = tag.get_text()
    fields.setdefault('__EVENTTARGET', '')
    fields.setdefault('__EVENTARGUMENT', '')
    return fields

def clean_text(text):
    return ' '.join((text or '').split())

def find_postback_target(soup, row_text, contains):
    row_text = row_text.lower()
    for fila in soup.select('tr'):
        if row_text and row_text not in fila.get_text(' ', strip=True).lower():
            continue
        link = fila.find('a', href=lambda h: h and contains in str(h))
        if link:
            match = re.search(r"__doPostBack\('([^']+)'", link['href'])
            if match:
                return match.group(1)
    return None

def extract_user_info(html):
    soup = BeautifulSoup(html, 'html.parser')

    def text_by_id(element_id):
        node = soup.find(id=element_id)
        return clean_text(node.get_text(' ', strip=True)) if node else ''

    cuenta = soup.find(id='dnn_ctr2736_SAP_Alumnos_btnPerfilUsuario_NombreInsititucion')
    cuenta_url = urljoin(BASE_URL, cuenta.get('href', '')) if cuenta and cuenta.get('href') else ''

    return {
        'usuario': text_by_id('dnn_ctr2736_SAP_Alumnos_lblPerfilUsuario_usuario'),
        'pais': text_by_id('dnn_ctr2736_SAP_Alumnos_lblPerfilUsuario_Pais'),
        'nombre': text_by_id('dnn_ctr2736_SAP_Alumnos_lblPerfilUsuario_NombreUsuario'),
        'cuenta': clean_text(cuenta.get_text(' ', strip=True)) if cuenta else '',
        'cuenta_url': cuenta_url,
        'grupo': text_by_id('dnn_ctr2736_SAP_Alumnos_lblPerfilUsuario_Grupo'),
        'ciclo': text_by_id('dnn_ctr2736_SAP_Alumnos_lblPerfilUsuario_Ciclo'),
        'estado': text_by_id('dnn_ctr2736_SAP_Alumnos_lblProgramaUsuario_Estado'),
    }

def extraer_grupos_cuenta(cuenta_url, headers):
    if not cuenta_url:
        return []

    cuenta_headers = {**headers, 'Referer': cuenta_url}
    r = session.get(cuenta_url, headers=cuenta_headers)
    if r.status_code != 200 or 'Login' in r.url or 'login' in r.url:
        return []

    soup = BeautifulSoup(r.text, 'html.parser')
    target = None
    link = soup.find('a', id=re.compile(r'btnListadoAlumnos$'))
    if link and link.get('href'):
        match = re.search(r"__doPostBack\('([^']+)'", link['href'])
        if match:
            target = match.group(1)
    if not target:
        return []

    fields = get_form_fields(r.text)
    payload = {
        **fields,
        '__EVENTTARGET': target,
        '__EVENTARGUMENT': '',
    }
    r_grupos = session.post(cuenta_url, data=payload, headers=cuenta_headers)
    soup_grupos = BeautifulSoup(r_grupos.text, 'html.parser')

    grupos = []
    vistos = set()
    for link in soup_grupos.select('table[id*="grdvListadoGrupos"] a[href*="btnSelectGrupo"]'):
        nombre = clean_text(link.get_text(' ', strip=True))
        if nombre and nombre not in vistos:
            grupos.append(nombre)
            vistos.add(nombre)
    return grupos

def extraer_url_portal(html):
    match = re.search(r"window\.open\('([^']+)'", html)
    if not match:
        return ''
    url = match.group(1)
    if not url.startswith(('https://', 'http://')):
        return ''
    parts = urlsplit(url)
    query = urlencode(parse_qsl(parts.query, keep_blank_values=True))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))

def cargar_usuario(usuario_objetivo, headers):
    r = session.get(BASE_URL, headers=headers)
    if 'Login' in r.url or 'login' in r.url:
        return None, None, 'Sesion expirada. Vuelve a iniciar sesion.'

    fields = get_form_fields(r.text)
    payload_busqueda = {
        **fields,
        '__EVENTTARGET': '',
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
        'dnn$ctr2736$SAP_Alumnos$btnBuscarUsuario': 'Buscar',
    }
    r_busqueda = session.post(BASE_URL, data=payload_busqueda, headers=headers)
    soup_busqueda = BeautifulSoup(r_busqueda.text, 'html.parser')
    target = find_postback_target(soup_busqueda, usuario_objetivo, 'lnkBtnNomUser')
    if not target:
        return None, None, f'Usuario "{usuario_objetivo}" no encontrado.'

    fields2 = get_form_fields(r_busqueda.text)
    payload_select = {
        **fields2,
        '__EVENTTARGET': target,
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
    }
    r_select = session.post(BASE_URL, data=payload_select, headers=headers)
    return r_select, extract_user_info(r_select.text), None

def get_login_error(html):
    soup = BeautifulSoup(html, 'html.parser')
    for selector in ('.error', '.dnnFormMessage', '#dnn_ctr1716_SAP_Login_pnlLogin span'):
        text = ' '.join(node.get_text(' ', strip=True) for node in soup.select(selector))
        if text:
            return text
    if 'dnn_ctr1716_SAP_Login_pnlLogin' in html:
        return 'El sitio no acepto el inicio de sesion. Revisa usuario, contrasena o permisos del usuario.'
    return 'No se pudo confirmar el inicio de sesion en COV.'

def get_page_messages(html):
    soup = BeautifulSoup(html, 'html.parser')
    messages = []
    selectors = (
        '.dnnFormMessage',
        '.NormalRed',
        '.error',
        '[id*="lblMensaje"]',
        '[id*="lblError"]',
        '[id*="lblResultado"]',
    )
    for selector in selectors:
        for node in soup.select(selector):
            style = (node.get('style') or '').replace(' ', '').lower()
            if 'display:none' in style or node.has_attr('hidden'):
                continue
            text = ' '.join(node.get_text(' ', strip=True).split())
            if text and text not in messages:
                messages.append(text)
    return ' '.join(messages)

@app.route('/logo.svg')
def logo_svg():
    return send_file(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'FFFFF.svg'),
        mimetype='image/svg+xml'
    )

@app.route('/')
def index():
    return render_template_string(HTML_PAGE)

@app.route('/login', methods=['POST'])
def login():
    global session
    login_session = requests.Session()
    data = request.json
    login_url = "https://covsite1.progrentis.com/Login/tabid/1211/Default.aspx?returnurl=%2f"
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': login_url,
        'Origin': 'https://covsite1.progrentis.com',
    }
    r = login_session.get(login_url, headers=headers)
    fields = get_form_fields(r.text)
    payload = {
        **fields,
        'dnn$ctr1716$SAP_Login$tbxUsuario': data.get('usuario', '').strip(),
        'dnn$ctr1716$SAP_Login$tbxPass':    data.get('password', ''),
        'dnn$ctr1716$SAP_Login$btnLogin':   'INGRESAR',
    }
    r2 = login_session.post(login_url, data=payload, headers=headers)

    check = login_session.get(BASE_URL, headers=headers)
    if 'Login' not in check.url and 'dnn_ctr1716_SAP_Login_pnlLogin' not in check.text:
        session = login_session
        return jsonify({'ok': True})
    return jsonify({'ok': False, 'msg': get_login_error(r2.text)})

@app.route('/resetear', methods=['POST'])
def resetear():
    data = request.json
    usuario_objetivo = data['usuario'].strip()
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': BASE_URL,
        'Origin': 'https://covsite1.progrentis.com',
    }

    r = session.get(BASE_URL, headers=headers)
    if 'Login' in r.url or 'login' in r.url:
        return jsonify({'ok': False, 'msg': 'Sesion expirada. Vuelve a iniciar sesion.'})

    fields = get_form_fields(r.text)

    payload_busqueda = {
        **fields,
        '__EVENTTARGET': '',
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
        'dnn$ctr2736$SAP_Alumnos$btnBuscarUsuario': 'Buscar',
    }
    r_busqueda = session.post(BASE_URL, data=payload_busqueda, headers=headers)
    soup_busqueda = BeautifulSoup(r_busqueda.text, 'html.parser')
    fields2 = get_form_fields(r_busqueda.text)

    reset_target = None
    filas = soup_busqueda.select('tr')
    for fila in filas:
        texto_fila = fila.get_text().lower()
        if usuario_objetivo.lower() in texto_fila:
            link = fila.find('a', href=lambda h: h and 'imgBtnCambiarPswdUsuario' in str(h))
            if link:
                match = re.search(r"__doPostBack\('([^']+)'", link['href'])
                if match:
                    reset_target = match.group(1)
                    break

    if not reset_target:
        return jsonify({'ok': False, 'msg': f'Usuario "{usuario_objetivo}" no encontrado.'})

    payload_select = {
        **fields2,
        '__EVENTTARGET': reset_target,
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
    }
    r_select = session.post(BASE_URL, data=payload_select, headers=headers)
    fields3 = get_form_fields(r_select.text)

    payload_reset = {
        **fields3,
        '__EVENTTARGET': '',
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
        'dnn$ctr2736$SAP_Alumnos$tbxNuevoPass': PASSWORD_FIJA,
        'dnn$ctr2736$SAP_Alumnos$hdfNuevoPass': PASSWORD_FIJA,
        'dnn$ctr2736$SAP_Alumnos$btnAceptarNuevoPass': 'Confirmar',
    }
    r_final = session.post(BASE_URL, data=payload_reset, headers=headers)

    mensajes = get_page_messages(r_final.text)
    mensajes_lower = mensajes.lower()
    if r_final.status_code == 200 and (
        'contraseña se reestableció' in mensajes_lower
        or 'contrasena se reestablecio' in mensajes_lower
        or 'contraseña se restableció' in mensajes_lower
        or 'contrasena se restablecio' in mensajes_lower
    ):
        return jsonify({'ok': True, 'msg': mensajes or f'Contrasena de "{usuario_objetivo}" restablecida a {PASSWORD_FIJA}'})
    return jsonify({'ok': False, 'msg': mensajes or 'COV no confirmo el cambio de contrasena.'})

@app.route('/consultar_usuario', methods=['POST'])
def consultar_usuario():
    data = request.json
    usuario_objetivo = data['usuario'].strip()
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': BASE_URL,
        'Origin': 'https://covsite1.progrentis.com',
    }
    _, info, error = cargar_usuario(usuario_objetivo, headers)
    if error:
        return jsonify({'ok': False, 'msg': error})
    grupo = info.get('grupo') or 'sin grupo detectado'
    nombre = info.get('nombre') or usuario_objetivo
    return jsonify({'ok': True, 'info': info, 'msg': f'{nombre} está en {grupo}.'})

@app.route('/grupos_usuario', methods=['POST'])
def grupos_usuario():
    data = request.json
    usuario_objetivo = data['usuario'].strip()
    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': BASE_URL,
        'Origin': 'https://covsite1.progrentis.com',
    }
    _, info, error = cargar_usuario(usuario_objetivo, headers)
    if error:
        return jsonify({'ok': False, 'msg': error})
    grupos = extraer_grupos_cuenta(info.get('cuenta_url'), headers)
    return jsonify({
        'ok': True,
        'grupo_actual': info.get('grupo', ''),
        'grupos': grupos,
        'msg': f'{len(grupos)} grupos disponibles.'
    })

@app.route('/trasladar', methods=['POST'])
def trasladar():
    data = request.json
    usuario_objetivo = data['usuario'].strip()
    grupo_destino = data['grupo'].strip()
    if not grupo_destino:
        return jsonify({'ok': False, 'msg': 'Indica el grupo destino.'})

    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': BASE_URL,
        'Origin': 'https://covsite1.progrentis.com',
    }
    r_select, info, error = cargar_usuario(usuario_objetivo, headers)
    if error:
        return jsonify({'ok': False, 'msg': error})

    grupo_origen = info.get('grupo', '')
    if clean_text(grupo_origen).lower() == clean_text(grupo_destino).lower():
        return jsonify({'ok': False, 'msg': f'El usuario ya está en el grupo {grupo_origen}.'})

    fields = get_form_fields(r_select.text)
    payload_traslado = {
        **fields,
        '__EVENTTARGET': '',
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
        'dnn$ctr2736$SAP_Alumnos$hdfEditNuevoGrupo': grupo_destino,
        'dnn$ctr2736$SAP_Alumnos$btnEditUsuarioAceptar': 'Confirmar',
    }
    r_final = session.post(BASE_URL, data=payload_traslado, headers=headers)
    mensajes = get_page_messages(r_final.text)

    _, info_final, error_final = cargar_usuario(usuario_objetivo, headers)
    if error_final:
        return jsonify({'ok': False, 'msg': mensajes or error_final})

    grupo_final = clean_text(info_final.get('grupo', ''))
    if grupo_final.lower() == clean_text(grupo_destino).lower():
        return jsonify({
            'ok': True,
            'info': info_final,
            'msg': f'{usuario_objetivo} trasladado de {grupo_origen or "grupo anterior"} a {grupo_final}.'
        })

    detalle = mensajes or f'COV no confirmó el traslado. Grupo actual detectado: {grupo_final or "sin dato"}.'
    return jsonify({'ok': False, 'info': info_final, 'msg': detalle})

@app.route('/portal_usuario', methods=['POST'])
def portal_usuario():
    data = request.json
    usuario_objetivo = data['usuario'].strip()
    if not usuario_objetivo:
        return jsonify({'ok': False, 'msg': 'Indica el usuario.'})

    headers = {
        'User-Agent': 'Mozilla/5.0',
        'Referer': BASE_URL,
        'Origin': 'https://covsite1.progrentis.com',
    }
    r = session.get(BASE_URL, headers=headers)
    if 'Login' in r.url or 'login' in r.url:
        return jsonify({'ok': False, 'msg': 'Sesion expirada. Vuelve a iniciar sesion.'})

    fields = get_form_fields(r.text)
    payload_busqueda = {
        **fields,
        '__EVENTTARGET': '',
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
        'dnn$ctr2736$SAP_Alumnos$btnBuscarUsuario': 'Buscar',
    }
    r_busqueda = session.post(BASE_URL, data=payload_busqueda, headers=headers)
    soup_busqueda = BeautifulSoup(r_busqueda.text, 'html.parser')
    target = find_postback_target(soup_busqueda, usuario_objetivo, 'imgBtnAccesoPortal')
    if not target:
        return jsonify({'ok': False, 'msg': f'No encontré acceso a portal para "{usuario_objetivo}".'})

    fields2 = get_form_fields(r_busqueda.text)
    payload_portal = {
        **fields2,
        '__EVENTTARGET': target,
        '__EVENTARGUMENT': '',
        'dnn$ctr2736$SAP_Alumnos$ddlCicloAnterior': '0',
        'dnn$ctr2736$SAP_Alumnos$tbxUsuario': usuario_objetivo,
    }
    r_portal = session.post(BASE_URL, data=payload_portal, headers=headers)
    portal_url = extraer_url_portal(r_portal.text)
    if portal_url:
        return jsonify({'ok': True, 'url': portal_url, 'msg': f'Acceso generado para "{usuario_objetivo}".'})
    return jsonify({'ok': False, 'msg': get_page_messages(r_portal.text) or 'COV no devolvió el enlace de acceso a portal.'})


HTML_PAGE = """<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Operaciones COV — Mentora</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600;700&family=DM+Sans:ital,wght@0,400;0,500;0,600;0,700&family=DM+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

    :root {
      --brand:        #289889;
      --brand-deep:   #1a6b5f;
      --brand-dark:   #0b2924;
      --brand-dim:    #71C9CD;
      --brand-soft:   rgba(40,152,137,0.06);
      --brand-ring:   rgba(40,152,137,0.12);
      --brand-shadow: rgba(40,152,137,0.22);
      --lime:         #97C94C;
      --canvas:       #edeae5;
      --surface:      #ffffff;
      --nav-bg:       #0a1120;
      --nav-border:   rgba(255,255,255,0.07);
      --ink:          #111111;
      --muted:        #6B7280;
      --faint:        #9CA3AF;
      --warm-100:     #f0ede8;
      --warm-200:     #e6e2dd;
      --warm-300:     #d0ccc6;
      --warm-400:     #b0aba4;
      --warm-500:     #6b6665;
      --border:       #d5cfc8;
      --card-shadow:       0 1px 2px rgba(0,0,0,0.04), 0 4px 16px rgba(0,0,0,0.06);
      --card-shadow-hover: 0 4px 8px rgba(0,0,0,0.06), 0 14px 36px rgba(0,0,0,0.10);
      --icon-soft:    #eaf7f5;
      --ok-bg:  #eaf7f5; --ok-bd:  #9ddcd6; --ok-fg:  #1f7a6d;
      --err-bg: #fdf2f2; --err-bd: #f5a5a5; --err-fg: #9b2c2c;
      --load-bg:#fff8ec; --load-bd:#f8d98c; --load-fg:#92600a;
    }

    html, body { height: 100%; }

    body {
      font-family: 'DM Sans', sans-serif;
      background: var(--canvas);
      color: var(--ink);
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      -webkit-font-smoothing: antialiased;
      -moz-osx-font-smoothing: grayscale;
    }

    /* ── Nav ── */
    .nav {
      position: sticky; top: 0; z-index: 50;
      height: 56px;
      background: var(--nav-bg);
      border-bottom: 1px solid var(--nav-border);
      display: flex; align-items: center; justify-content: space-between;
      padding: 0 28px;
    }

    .nav-brand {
      display: flex; align-items: center; gap: 12px;
      text-decoration: none;
    }

    .nav-logo {
      height: 26px;
      width: auto;
      display: block;
    }

    .nav-sep {
      width: 1px; height: 16px;
      background: rgba(255,255,255,0.15); align-self: center;
    }

    .nav-sub {
      font-family: 'DM Mono', monospace;
      font-size: 11px; font-weight: 500;
      letter-spacing: 0.10em;
      color: rgba(255,255,255,0.42);
      text-transform: uppercase;
    }

    .nav-status {
      display: inline-flex; align-items: center; gap: 8px;
      padding: 6px 12px;
      background: rgba(40,152,137,0.12);
      border: 1px solid rgba(40,152,137,0.32);
      border-radius: 999px;
      font-family: 'DM Mono', monospace;
      font-size: 11px; color: #b9ece2; letter-spacing: 0.04em;
    }
    .nav-status::before {
      content: '';
      width: 6px; height: 6px; border-radius: 50%;
      background: var(--brand);
      box-shadow: 0 0 0 3px rgba(40,152,137,0.18);
    }

    /* ── Main ── */
    main {
      flex: 1; width: 100%; max-width: 1120px;
      margin: 0 auto; padding: 32px 24px 40px;
      display: flex; flex-direction: column; gap: 20px;
    }

    /* ── Page header ── */
    .page-head {
      display: flex; flex-direction: column; gap: 6px;
      padding: 2px 2px 4px;
    }

    .eyebrow {
      font-size: 10px; font-weight: 700;
      letter-spacing: 0.14em; text-transform: uppercase;
      color: var(--warm-500);
      display: inline-flex; align-items: center; gap: 8px;
    }
    .eyebrow::after {
      content: ''; flex: 0 0 28px; height: 1px;
      background: var(--warm-300);
    }

    .page-title {
      font-family: 'Space Grotesk', sans-serif;
      font-weight: 700; font-size: 26px;
      letter-spacing: -0.025em; line-height: 1.15;
      color: var(--ink);
    }

    .page-sub {
      font-size: 13px; color: var(--muted);
      max-width: 64ch; line-height: 1.5;
    }

    /* ── 3-column grid ── */
    .cols-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 16px;
      align-items: start;
    }

    /* ── Cards ── */
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--card-shadow);
      overflow: hidden;
      opacity: 0;
      transform: translateY(10px);
      animation: cardReveal 0.5s cubic-bezier(0.16,1,0.3,1) forwards;
      transition: box-shadow 220ms cubic-bezier(0.16,1,0.3,1);
    }
    .card:hover { box-shadow: var(--card-shadow-hover); }
    .card.c1 { animation-delay: 0ms; }
    .card.c2 { animation-delay: 80ms; }
    .card.c3 { animation-delay: 160ms; }
    .card.c4 { animation-delay: 240ms; }

    /* Banda de color CXC en los 3 cards de pasos */
    .cols-grid .card {
      border-top: 3px solid var(--brand);
    }

    @keyframes cardReveal {
      to { opacity: 1; transform: translateY(0); }
    }

    .card-header {
      padding: 16px 20px;
      border-bottom: 1px solid var(--warm-100);
      display: flex; align-items: center; gap: 12px;
      background: linear-gradient(135deg, rgba(40,152,137,0.05) 0%, transparent 65%);
    }

    /* Ícono de paso — contenedor redondeado estilo CXC */
    .step {
      width: 32px; height: 32px;
      border-radius: 9px;
      background: var(--brand);
      color: #fff;
      font-family: 'Space Grotesk', sans-serif;
      font-size: 12px; font-weight: 700;
      display: flex; align-items: center; justify-content: center;
      flex-shrink: 0;
      box-shadow: 0 2px 8px rgba(40,152,137,0.28);
      transition: background 0.25s, border-color 0.25s, color 0.25s, box-shadow 0.25s;
    }
    .step.inactive {
      background: var(--warm-100);
      border: 1.5px solid var(--warm-200);
      color: var(--warm-400);
      box-shadow: none;
    }

    .card-head-text { display: flex; flex-direction: column; gap: 1px; min-width: 0; }

    .card-label {
      font-size: 10px; font-weight: 700;
      letter-spacing: 0.08em; text-transform: uppercase;
      color: var(--warm-500);
    }

    .card-title {
      font-family: 'Space Grotesk', sans-serif;
      font-size: 14px; font-weight: 600;
      letter-spacing: -0.012em;
      color: var(--ink); line-height: 1.25;
    }

    .card-body {
      padding: 16px 20px 18px;
      display: flex; flex-direction: column; gap: 12px;
    }

    /* ── Flags 2×2 ── */
    .flags-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 8px;
    }

    .flag-btn {
      display: flex; flex-direction: column;
      align-items: center; gap: 5px;
      padding: 14px 8px 12px;
      background: var(--surface);
      border: 1.5px solid var(--warm-200);
      border-radius: 12px;
      cursor: pointer; outline: none; user-select: none;
      font-family: inherit;
      transition: border-color 0.18s, box-shadow 0.18s, background 0.18s, transform 0.12s;
    }
    .flag-btn:hover:not(:disabled) {
      border-color: var(--brand);
      background: var(--brand-soft);
      box-shadow: 0 0 0 3px var(--brand-ring);
      transform: translateY(-1px);
    }
    .flag-btn.selected {
      border-color: var(--brand);
      background: var(--icon-soft);
      box-shadow: 0 2px 8px rgba(40,152,137,0.18), 0 0 0 3px var(--brand-ring);
    }
    .flag-btn.selected .flag-code { color: var(--brand-deep); }
    .flag-btn:disabled { opacity: 0.4; cursor: not-allowed; transform: none; }

    .flag-emoji { font-size: 24px; line-height: 1; }

    .flag-code {
      font-family: 'DM Mono', monospace;
      font-size: 11px; font-weight: 500;
      letter-spacing: 0.08em; color: var(--warm-500);
      text-transform: uppercase;
    }

    .flag-name { font-size: 10px; color: var(--faint); font-weight: 500; text-align: center; }

    /* ── Status row ── */
    .status-row {
      display: flex; align-items: center; gap: 10px;
      padding: 9px 12px;
      background: var(--warm-100);
      border: 1px solid var(--warm-200);
      border-radius: 10px;
      transition: background 0.25s, border-color 0.25s;
    }
    .status-row.connected {
      background: var(--icon-soft);
      border-color: var(--ok-bd);
    }

    .dot {
      width: 8px; height: 8px; border-radius: 50%;
      background: var(--warm-400); flex-shrink: 0;
      transition: background 0.25s, box-shadow 0.25s;
    }
    .dot.on {
      background: var(--lime);
      box-shadow: 0 0 0 4px rgba(151,201,76,0.18);
      animation: pulseDot 2.2s ease-in-out infinite;
    }
    @keyframes pulseDot {
      0%,100% { box-shadow: 0 0 0 4px rgba(151,201,76,0.18); }
      50%     { box-shadow: 0 0 0 6px rgba(151,201,76,0.06); }
    }

    #loginStatus {
      font-size: 12px; font-weight: 500;
      color: var(--warm-500); transition: color 0.25s;
    }
    #loginStatus.activo { color: var(--brand-deep); }

    /* ── Fields ── */
    .fields { display: flex; flex-direction: column; gap: 10px; }
    .field  { display: flex; flex-direction: column; gap: 5px; }

    label {
      font-size: 10px; font-weight: 700;
      letter-spacing: 0.08em; text-transform: uppercase;
      color: var(--warm-500);
    }

    input[type=text], input[type=password], select {
      width: 100%; padding: 10px 13px;
      background: var(--surface);
      border: 1px solid var(--warm-200);
      border-radius: 10px;
      font-family: 'DM Sans', sans-serif;
      font-size: 14px; color: var(--ink);
      outline: none;
      transition: border-color 0.18s, box-shadow 0.18s;
    }
    input::placeholder { color: var(--faint); }
    select {
      appearance: none; -webkit-appearance: none;
      cursor: pointer;
      background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%236b6665' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'%3E%3C/polyline%3E%3C/svg%3E");
      background-repeat: no-repeat;
      background-position: right 13px center;
      padding-right: 34px;
    }
    select:invalid { color: var(--faint); }
    input:focus, select:focus {
      border-color: var(--brand);
      box-shadow: 0 0 0 3px var(--brand-ring);
    }
    input:disabled, select:disabled {
      background: var(--warm-100); color: var(--warm-400); cursor: not-allowed;
    }

    /* ── Buttons ── */
    .btn {
      width: 100%; padding: 11px 14px;
      background: var(--brand); color: #fff;
      border: 1px solid var(--brand); border-radius: 10px;
      font-family: 'DM Sans', sans-serif;
      font-size: 14px; font-weight: 600;
      cursor: pointer;
      transition: background 0.15s, border-color 0.15s, box-shadow 0.18s, transform 0.1s;
      display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    }
    .btn:hover:not(:disabled) {
      background: var(--brand-deep); border-color: var(--brand-deep);
      box-shadow: 0 6px 18px var(--brand-shadow);
      transform: translateY(-1px);
    }
    .btn:active:not(:disabled) { transform: translateY(0); box-shadow: none; }
    .btn:disabled {
      background: var(--warm-100); color: var(--warm-400);
      border-color: var(--warm-200); cursor: not-allowed;
    }
    .btn.secondary {
      background: transparent;
      border: 1px solid var(--warm-200);
      color: var(--warm-500);
    }
    .btn.secondary:hover:not(:disabled) {
      background: var(--brand-soft);
      border-color: var(--brand); color: var(--brand-deep);
      box-shadow: 0 0 0 3px var(--brand-ring);
    }

    /* ── User info ── */
    .user-card {
      display: none; padding: 11px 13px;
      border-radius: 10px;
      background: var(--warm-100); border: 1px solid var(--warm-200);
      font-family: 'DM Mono', monospace;
      font-size: 10.5px; color: var(--warm-500);
      line-height: 1.7; white-space: pre-line;
    }

    /* ── Action circles — horizontal list ── */
    .actions-grid {
      display: none;
      grid-template-columns: 1fr;
      gap: 7px;
    }

    .action-circle {
      min-width: 0; padding: 11px 14px;
      border-radius: 12px;
      border: 1.5px solid var(--warm-200);
      background: var(--surface); color: var(--warm-500);
      display: flex; flex-direction: row;
      align-items: center; justify-content: flex-start; gap: 12px;
      cursor: pointer; font-family: 'DM Sans', sans-serif;
      text-align: left;
      transition: border-color 0.18s, background 0.18s, box-shadow 0.18s, transform 0.12s, color 0.18s;
    }
    .action-circle .ico {
      width: 34px; height: 34px; border-radius: 9px;
      background: var(--icon-soft);
      color: var(--brand);
      display: flex; align-items: center; justify-content: center;
      flex-shrink: 0;
      transition: background 0.18s, color 0.18s;
    }
    .action-circle .ico svg { width: 17px; height: 17px; }
    .action-circle span {
      font-size: 13px; font-weight: 600;
      letter-spacing: 0.005em; line-height: 1.25;
      text-align: left; max-width: none;
    }
    .action-circle:hover:not(:disabled),
    .action-circle.selected {
      border-color: var(--brand);
      background: var(--icon-soft);
      box-shadow: 0 2px 8px rgba(40,152,137,0.18), 0 0 0 3px var(--brand-ring);
      color: var(--brand-deep);
      transform: translateY(-1px);
    }
    .action-circle:hover:not(:disabled) .ico,
    .action-circle.selected .ico {
      background: var(--brand); color: #fff;
    }
    .action-circle:disabled {
      opacity: 0.45; cursor: not-allowed; transform: none; box-shadow: none;
    }
    .action-circle:disabled .ico {
      background: var(--warm-100); color: var(--warm-400);
    }

    .action-panel {
      display: none; padding: 13px; margin-top: 2px;
      border-radius: 12px;
      background: var(--warm-100); border: 1px solid var(--warm-200);
    }

    /* ── Resultado ── */
    .resultado {
      padding: 12px 16px; border-radius: 10px;
      font-size: 13.5px; font-weight: 500; line-height: 1.5;
      display: none; border: 1px solid transparent;
      animation: pop 0.22s ease both;
    }
    @keyframes pop {
      from { opacity: 0; transform: translateY(4px); }
      to   { opacity: 1; transform: translateY(0); }
    }
    .ok      { background: var(--ok-bg);   color: var(--ok-fg);   border-color: var(--ok-bd); }
    .err     { background: var(--err-bg);  color: var(--err-fg);  border-color: var(--err-bd); }
    .loading { background: var(--load-bg); color: var(--load-fg); border-color: var(--load-bd); }

    /* ── Historial ── */
    .historial-list {
      list-style: none; display: flex; flex-direction: column; gap: 6px;
      max-height: 180px; overflow-y: auto; padding-right: 2px;
    }
    .historial-list::-webkit-scrollbar { width: 4px; }
    .historial-list::-webkit-scrollbar-track { background: transparent; }
    .historial-list::-webkit-scrollbar-thumb { background: var(--warm-300); border-radius: 2px; }
    .historial-list li {
      font-family: 'DM Mono', monospace; font-size: 11px;
      color: var(--warm-500); padding: 8px 12px;
      background: var(--warm-100); border-radius: 8px;
      animation: pop 0.2s ease both;
    }

    /* ── Footer ── */
    .footer {
      border-top: 1px solid var(--warm-200);
      background: rgba(255,255,255,0.6);
      padding: 14px 20px; text-align: center;
      font-size: 11px; color: var(--warm-400);
      display: flex; flex-direction: column; align-items: center; gap: 4px;
    }
    .pw-badge {
      font-family: 'DM Mono', monospace;
      color: var(--brand); font-size: 11px; letter-spacing: 0.04em;
    }

    /* ── Responsive ── */
    @media (max-width: 960px) {
      main { max-width: 640px; padding: 24px 20px 32px; }
      .cols-grid { grid-template-columns: 1fr; gap: 14px; }
      .flags-grid { grid-template-columns: repeat(4, minmax(0,1fr)); gap: 8px; }
    }

    @media (max-width: 540px) {
      .nav { padding: 0 16px; }
      .nav-sub, .nav-sep { display: none; }
      .nav-status { padding: 5px 10px; font-size: 10.5px; }
      main { padding: 18px 14px 26px; }
      .page-title { font-size: 22px; }
      .flags-grid { grid-template-columns: repeat(2, minmax(0,1fr)); }
      .card-header { padding: 14px 16px; }
      .card-body { padding: 14px 16px 16px; }
    }
  </style>
</head>
<body>

  <nav class="nav">
    <a href="#" class="nav-brand" aria-label="Mentora">
      <img src="/logo.svg" alt="Mentora" class="nav-logo">
      <span class="nav-sep"></span>
      <span class="nav-sub">COV Ops</span>
    </a>
    <span class="nav-status">Entorno seguro</span>
  </nav>

  <main>

    <header class="page-head">
      <span class="eyebrow">Panel de Soporte</span>
    </header>

    <div class="cols-grid">

      <!-- Columna 1 · País -->
      <section class="card c1">
        <div class="card-header">
          <span class="step" id="step1">1</span>
          <div class="card-head-text">
            <span class="card-label">País</span>
            <span class="card-title">Cuenta institucional</span>
          </div>
        </div>
        <div class="card-body">
          <div class="flags-grid">
            <button class="flag-btn" id="flag-CR" onclick="loginConPais('CR')" title="Costa Rica">
              <span class="flag-emoji">🇨🇷</span>
              <span class="flag-code">CR</span>
              <span class="flag-name">Costa Rica</span>
            </button>
            <button class="flag-btn" id="flag-RD" onclick="loginConPais('RD')" title="República Dominicana">
              <span class="flag-emoji">🇩🇴</span>
              <span class="flag-code">RD</span>
              <span class="flag-name">R. Dominicana</span>
            </button>
            <button class="flag-btn" id="flag-MX" onclick="loginConPais('MX')" title="México">
              <span class="flag-emoji">🇲🇽</span>
              <span class="flag-code">MX</span>
              <span class="flag-name">México</span>
            </button>
            <button class="flag-btn" id="flag-PA" onclick="loginConPais('PA')" title="Panamá">
              <span class="flag-emoji">🇵🇦</span>
              <span class="flag-code">PA</span>
              <span class="flag-name">Panamá</span>
            </button>
          </div>
          <div class="status-row">
            <span class="dot" id="statusDot"></span>
            <p id="loginStatus">Selecciona un país para conectar</p>
          </div>
        </div>
      </section>

      <!-- Columna 2 · Estudiante -->
      <section class="card c2">
        <div class="card-header">
          <span class="step inactive" id="step2">2</span>
          <div class="card-head-text">
            <span class="card-label">Estudiante</span>
            <span class="card-title">Confirma el usuario</span>
          </div>
        </div>
        <div class="card-body">
          <div class="fields">
            <div class="field">
              <label for="usuarioActivo">Nombre de usuario</label>
              <input type="text" id="usuarioActivo" placeholder="Usuario COV"
                     onkeydown="if(event.key==='Enter') confirmarUsuario()" disabled>
            </div>
            <button class="btn" onclick="confirmarUsuario()" id="btnConfirmarUsuario" disabled>
              Confirmar usuario
            </button>
            <div id="infoUsuario" class="user-card"></div>
          </div>
        </div>
      </section>

      <!-- Columna 3 · Acción -->
      <section class="card c3">
        <div class="card-header">
          <span class="step inactive" id="step3">3</span>
          <div class="card-head-text">
            <span class="card-label">Acción</span>
            <span class="card-title">Elige qué hacer</span>
          </div>
        </div>
        <div class="card-body">
          <div class="fields">
            <div class="actions-grid" id="accionesUsuario">
              <button class="action-circle" onclick="seleccionarAccion('reset')" id="accionReset" disabled>
                <span class="ico" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
                       stroke-linecap="round" stroke-linejoin="round">
                    <path d="M3 12a9 9 0 1 0 3-6.7"/>
                    <polyline points="3 4 3 10 9 10"/>
                  </svg>
                </span>
                <span>Restablecer contraseña</span>
              </button>
              <button class="action-circle" onclick="seleccionarAccion('traslado')" id="accionTraslado" disabled>
                <span class="ico" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
                       stroke-linecap="round" stroke-linejoin="round">
                    <polyline points="17 1 21 5 17 9"/>
                    <path d="M3 11V9a4 4 0 0 1 4-4h14"/>
                    <polyline points="7 23 3 19 7 15"/>
                    <path d="M21 13v2a4 4 0 0 1-4 4H3"/>
                  </svg>
                </span>
                <span>Trasladar grupo</span>
              </button>
              <button class="action-circle" onclick="seleccionarAccion('portal')" id="accionPortal" disabled>
                <span class="ico" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
                       stroke-linecap="round" stroke-linejoin="round">
                    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>
                    <polyline points="15 3 21 3 21 9"/>
                    <line x1="10" y1="14" x2="21" y2="3"/>
                  </svg>
                </span>
                <span>Abrir portal</span>
              </button>
            </div>
            <div class="action-panel" id="panelTraslado">
              <div class="fields">
                <div class="field">
                  <label for="grupoDestino">Grupo destino</label>
                  <select id="grupoDestino" disabled required>
                    <option value="">Confirma un usuario primero</option>
                  </select>
                </div>
                <button class="btn" onclick="hacerTraslado()" id="btnTrasladar" disabled>
                  Confirmar traslado
                </button>
              </div>
            </div>
          </div>
        </div>
      </section>

    </div><!-- /cols-grid -->

    <div id="resultado" class="resultado"></div>

    <!-- Card · Historial -->
    <section class="card c4" id="historialDiv" style="display:none">
      <div class="card-header">
        <span class="step" style="background:var(--warm-100);color:var(--warm-500);box-shadow:none;border:1.5px solid var(--warm-200);">
          <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor"
               stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="9"/>
            <polyline points="12 7 12 12 15 14"/>
          </svg>
        </span>
        <div class="card-head-text">
          <span class="card-label">Registro</span>
          <span class="card-title">Historial de sesión</span>
        </div>
      </div>
      <div class="card-body">
        <ul id="historialLista" class="historial-list"></ul>
      </div>
    </section>

  </main>

  <footer class="footer">
    <div>Mentora · COV Ops · uso interno</div>
    <div>Contraseña fija aplicada en resets: <span class="pw-badge">1234567</span></div>
  </footer>

<script>
  var logueado = false;
  var paisActual = null;
  var usuarioConfirmado = null;
  var infoConfirmada = null;
  var gruposCargados = false;

  var CREDS = {
    'CR': { usuario: 'mentoracr@dist',  password: 'Progrentis2022' },
    'RD': { usuario: 'mentorado@dist',  password: 'Progrentis2023' },
    'MX': { usuario: 'Mentoramx@dist',  password: '123456789'      },
    'PA': { usuario: 'Mentorapa@dist',  password: 'Mentora2024'    }
  };

  var NOMBRES = { 'CR': 'Costa Rica', 'RD': 'República Dominicana', 'MX': 'México', 'PA': 'Panamá' };

  function loginConPais(pais) {
    var cred = CREDS[pais];
    var flags = document.querySelectorAll('.flag-btn');
    flags.forEach(function(b){ b.disabled = true; });
    flags.forEach(function(b){ b.classList.remove('selected'); });
    document.getElementById('flag-' + pais).classList.add('selected');
    var cambiando = logueado && paisActual && paisActual !== pais;
    mostrarResultado((cambiando ? 'Cambiando a ' : 'Conectando como ') + NOMBRES[pais] + '...', 'loading');
    document.getElementById('loginStatus').textContent = 'Conectando...';
    document.querySelector('.status-row').classList.remove('connected');
    setUsuarioControls(false);
    resetUsuarioConfirmado(true);
    fetch('/login', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(cred)
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      if (data.ok) {
        logueado = true;
        paisActual = pais;
        document.getElementById('loginStatus').textContent = NOMBRES[pais] + ' — Sesion activa';
        document.getElementById('loginStatus').className = 'activo';
        document.getElementById('statusDot').className = 'dot on';
        document.querySelector('.status-row').classList.add('connected');
        document.getElementById('step2').className = 'step';
        document.getElementById('step3').className = 'step inactive';
        setUsuarioControls(true);
        mostrarResultado('✓ Conectado como ' + NOMBRES[pais] + '. Confirma un usuario para continuar.', 'ok');
        document.getElementById('usuarioActivo').focus();
        flags.forEach(function(b){ b.disabled = false; });
      } else {
        mostrarResultado(data.msg || 'Error al conectar', 'err');
        flags.forEach(function(b){ b.disabled = false; });
        document.getElementById('flag-' + pais).classList.remove('selected');
        if (paisActual) {
          document.getElementById('flag-' + paisActual).classList.add('selected');
          document.getElementById('loginStatus').textContent = NOMBRES[paisActual] + ' — Sesion activa';
          setUsuarioControls(true);
        } else {
          document.getElementById('loginStatus').textContent = 'Selecciona un país para conectar';
        }
      }
    })
    .catch(function() {
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      flags.forEach(function(b){ b.disabled = false; });
      document.getElementById('flag-' + pais).classList.remove('selected');
      if (paisActual) {
        document.getElementById('flag-' + paisActual).classList.add('selected');
        document.getElementById('loginStatus').textContent = NOMBRES[paisActual] + ' — Sesion activa';
        setUsuarioControls(true);
      } else {
        document.getElementById('loginStatus').textContent = 'Selecciona un país para conectar';
      }
    });
  }

  function confirmarUsuario() {
    var usuario = document.getElementById('usuarioActivo').value.trim();
    if (!usuario) { mostrarResultado('Ingresa el usuario a confirmar.', 'err'); return; }
    if (!logueado) { mostrarResultado('Primero debes conectarte.', 'err'); return; }
    var btn = document.getElementById('btnConfirmarUsuario');
    btn.disabled = true;
    btn.textContent = 'Confirmando...';
    resetUsuarioConfirmado(false);
    resetGruposDestino('Elige traslado para cargar grupos');
    mostrarResultado('Confirmando usuario "' + usuario + '"...', 'loading');
    fetch('/consultar_usuario', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ usuario: usuario })
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      mostrarResultado((data.ok ? '✓ ' : '✗ ') + data.msg, data.ok ? 'ok' : 'err');
      if (data.ok) {
        usuarioConfirmado = usuario;
        infoConfirmada = data.info;
        mostrarInfoUsuario(data.info);
        mostrarAcciones();
        setAccionesDisponibles(true);
        document.getElementById('step3').className = 'step';
      } else {
        resetGruposDestino('Confirma un usuario primero');
      }
      btn.disabled = false;
      btn.textContent = 'Confirmar usuario';
    })
    .catch(function() {
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      resetGruposDestino('Confirma un usuario primero');
      btn.disabled = false;
      btn.textContent = 'Confirmar usuario';
    });
  }

  function seleccionarAccion(accion) {
    if (!usuarioConfirmado) { mostrarResultado('Primero confirma un usuario.', 'err'); return; }
    document.querySelectorAll('.action-circle').forEach(function(btn){ btn.classList.remove('selected'); });
    document.getElementById('panelTraslado').style.display = 'none';
    if (accion === 'reset') {
      document.getElementById('accionReset').classList.add('selected');
      hacerReset();
    }
    if (accion === 'traslado') {
      document.getElementById('accionTraslado').classList.add('selected');
      document.getElementById('panelTraslado').style.display = 'block';
      cargarGruposSiHaceFalta();
    }
    if (accion === 'portal') {
      document.getElementById('accionPortal').classList.add('selected');
      abrirPortalUsuario();
    }
  }

  function hacerReset() {
    var usuario = usuarioConfirmado;
    if (!usuario) { mostrarResultado('Primero confirma un usuario.', 'err'); return; }
    setAccionesDisponibles(false);
    mostrarResultado('Restableciendo contrasena de "' + usuario + '"...', 'loading');
    fetch('/resetear', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ usuario: usuario })
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      mostrarResultado((data.ok ? '✓ ' : '✗ ') + data.msg, data.ok ? 'ok' : 'err');
      if (data.ok) agregarHistorial(usuario);
      setAccionesDisponibles(true);
    })
    .catch(function() {
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      setAccionesDisponibles(true);
    });
  }

  function hacerTraslado() {
    var usuario = usuarioConfirmado;
    var grupo = document.getElementById('grupoDestino').value;
    if (!usuario) { mostrarResultado('Primero confirma un usuario.', 'err'); return; }
    if (!grupo) { mostrarResultado('Ingresa el grupo destino.', 'err'); return; }
    if (!logueado) { mostrarResultado('Primero debes conectarte.', 'err'); return; }
    var btn = document.getElementById('btnTrasladar');
    btn.disabled = true;
    btn.textContent = 'Trasladando...';
    setAccionesDisponibles(false);
    mostrarResultado('Trasladando "' + usuario + '" al grupo "' + grupo + '"...', 'loading');
    fetch('/trasladar', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ usuario: usuario, grupo: grupo })
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      mostrarResultado((data.ok ? '✓ ' : '✗ ') + data.msg, data.ok ? 'ok' : 'err');
      if (data.info) mostrarInfoUsuario(data.info);
      if (data.ok) agregarHistorial(usuario, 'grupo ' + grupo);
      setAccionesDisponibles(true);
      btn.textContent = 'Confirmar traslado';
    })
    .catch(function() {
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      setAccionesDisponibles(true);
      btn.textContent = 'Confirmar traslado';
    });
  }

  function cargarGruposSiHaceFalta() {
    if (!usuarioConfirmado) { mostrarResultado('Primero confirma un usuario.', 'err'); return; }
    if (gruposCargados) {
      document.getElementById('grupoDestino').focus();
      return;
    }
    resetGruposDestino('Cargando grupos...');
    setAccionesDisponibles(false);
    mostrarResultado('Cargando grupos disponibles para "' + usuarioConfirmado + '"...', 'loading');
    fetch('/grupos_usuario', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ usuario: usuarioConfirmado })
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      if (data.ok) {
        gruposCargados = true;
        cargarGruposDestino(data.grupos || [], data.grupo_actual || (infoConfirmada && infoConfirmada.grupo) || '');
        mostrarResultado('✓ ' + data.msg, 'ok');
        document.getElementById('grupoDestino').focus();
      } else {
        resetGruposDestino('No se pudieron cargar grupos');
        mostrarResultado('✗ ' + (data.msg || 'No se pudieron cargar grupos.'), 'err');
      }
      setAccionesDisponibles(true);
    })
    .catch(function() {
      resetGruposDestino('No se pudieron cargar grupos');
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      setAccionesDisponibles(true);
    });
  }

  function abrirPortalUsuario() {
    var usuario = usuarioConfirmado;
    if (!usuario) { mostrarResultado('Primero confirma un usuario.', 'err'); return; }
    if (!logueado) { mostrarResultado('Primero debes conectarte.', 'err'); return; }
    var portalWindow = window.open('', '_blank');
    setAccionesDisponibles(false);
    mostrarResultado('Generando acceso a portal para "' + usuario + '"...', 'loading');
    fetch('/portal_usuario', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ usuario: usuario })
    })
    .then(function(r){ return r.json(); })
    .then(function(data) {
      if (data.ok && data.url) {
        if (portalWindow) portalWindow.location.replace(data.url);
        mostrarResultado('✓ ' + data.msg, 'ok');
      } else {
        if (portalWindow) portalWindow.close();
        mostrarResultado('✗ ' + (data.msg || 'No se pudo generar el acceso.'), 'err');
      }
      setAccionesDisponibles(true);
    })
    .catch(function() {
      if (portalWindow) portalWindow.close();
      mostrarResultado('Error de conexion con el servidor local.', 'err');
      setAccionesDisponibles(true);
    });
  }

  function mostrarResultado(msg, tipo) {
    var div = document.getElementById('resultado');
    div.textContent = msg;
    div.className = 'resultado ' + tipo;
    div.style.display = 'block';
  }

  function mostrarInfoUsuario(info) {
    var div = document.getElementById('infoUsuario');
    div.textContent =
      'Usuario: ' + (info.usuario || '-') + '\\n' +
      'Nombre: ' + (info.nombre || '-') + '\\n' +
      'Cuenta: ' + (info.cuenta || '-') + '\\n' +
      'Grupo actual: ' + (info.grupo || '-') + '\\n' +
      'Estado: ' + (info.estado || '-');
    div.style.display = 'block';
  }

  function ocultarInfoUsuario() {
    var div = document.getElementById('infoUsuario');
    div.textContent = '';
    div.style.display = 'none';
  }

  function resetGruposDestino(texto) {
    var select = document.getElementById('grupoDestino');
    select.innerHTML = '';
    var option = document.createElement('option');
    option.value = '';
    option.textContent = texto || 'Consulta un usuario primero';
    select.appendChild(option);
    select.value = '';
    select.disabled = true;
    document.getElementById('btnTrasladar').disabled = true;
  }

  function cargarGruposDestino(grupos, grupoActual) {
    var select = document.getElementById('grupoDestino');
    select.innerHTML = '';
    var placeholder = document.createElement('option');
    placeholder.value = '';
    placeholder.textContent = grupos.length ? 'Selecciona grupo destino' : 'No se detectaron grupos';
    select.appendChild(placeholder);
    grupos.forEach(function(grupo) {
      var option = document.createElement('option');
      option.value = grupo;
      option.textContent = grupo === grupoActual ? grupo + ' (actual)' : grupo;
      if (grupo === grupoActual) option.disabled = true;
      select.appendChild(option);
    });
    select.value = '';
    select.disabled = grupos.length < 1;
    document.getElementById('btnTrasladar').disabled = true;
  }

  function setUsuarioControls(enabled) {
    document.getElementById('usuarioActivo').disabled = !enabled;
    document.getElementById('btnConfirmarUsuario').disabled = !enabled;
  }

  function setAccionesDisponibles(enabled) {
    ['accionReset', 'accionTraslado', 'accionPortal'].forEach(function(id) {
      document.getElementById(id).disabled = !enabled;
    });
    if (!enabled) document.getElementById('btnTrasladar').disabled = true;
    if (enabled && document.getElementById('grupoDestino').value) {
      document.getElementById('btnTrasladar').disabled = false;
    }
  }

  function resetUsuarioConfirmado(limpiarCampo) {
    usuarioConfirmado = null;
    infoConfirmada = null;
    gruposCargados = false;
    if (limpiarCampo) document.getElementById('usuarioActivo').value = '';
    ocultarInfoUsuario();
    resetGruposDestino('Confirma un usuario primero');
    setAccionesDisponibles(false);
    document.getElementById('accionesUsuario').style.display = 'none';
    document.getElementById('panelTraslado').style.display = 'none';
    document.querySelectorAll('.action-circle').forEach(function(btn){ btn.classList.remove('selected'); });
  }

  document.getElementById('usuarioActivo').addEventListener('input', function() {
    if (usuarioConfirmado && this.value.trim() !== usuarioConfirmado) {
      resetUsuarioConfirmado(false);
      document.getElementById('step3').className = 'step inactive';
    }
  });

  document.getElementById('grupoDestino').addEventListener('change', function() {
    document.getElementById('btnTrasladar').disabled = !this.value;
  });

  function mostrarAcciones() {
    document.getElementById('accionesUsuario').style.display = 'grid';
  }

  function agregarHistorial(usuario, accion) {
    document.getElementById('historialDiv').style.display = 'block';
    var li = document.createElement('li');
    var hora = new Date().toLocaleTimeString();
    li.textContent = hora + '  —  ' + usuario + '  →  ' + (accion || '1234567');
    document.getElementById('historialLista').prepend(li);
  }
</script>
</body>
</html>"""


if __name__ == '__main__':
    print("Abre tu navegador en: http://localhost:5007")
    app.run(debug=False, port=5007)
