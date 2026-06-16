import streamlit as st
import sqlite3
import pandas as pd
from datetime import datetime
import io
import os
import stripe
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors

# ==========================================
# CONFIGURĂRI SITEM ȘI DOSARE LOCALE
# ==========================================
STRIPE_SECRET_KEY = 'sk_test_123_aici_vei_pune_cheia_ta_reala_de_la_banca'
stripe.api_key = STRIPE_SECRET_KEY

# Creăm directorul pentru documentele clienților dacă nu există
IF_FOLDER = "incarcari_clienti"
if not os.path.exists(IF_FOLDER):
    os.makedirs(IF_FOLDER)

# --- 1. CONFIGURARE BAZĂ DE DATE ---
def init_db():
    conn = sqlite3.connect('tg_financial_v8.db')
    c = conn.cursor()
    
    c.execute('''CREATE TABLE IF NOT EXISTS firme (id INTEGER PRIMARY KEY AUTOINCREMENT, denumire TEXT NOT NULL, cui TEXT UNIQUE, reg_com TEXT, adresa TEXT, iban TEXT, banca TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS utilizatori (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, rol TEXT NOT NULL, firma_id INTEGER, FOREIGN KEY(firma_id) REFERENCES firme(id))''')
    c.execute('''CREATE TABLE IF NOT EXISTS plan_conturi (cod TEXT NOT NULL, nume TEXT NOT NULL, tip TEXT NOT NULL, firma_id INTEGER NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS jurnal (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT, tip_doc TEXT, doc TEXT, expl TEXT, deb TEXT, cred TEXT, suma REAL, firma_id INTEGER)''')
    c.execute('''CREATE TABLE IF NOT EXISTS salariati (id INTEGER PRIMARY KEY AUTOINCREMENT, nume_complet TEXT, cnp TEXT, functie TEXT, salariu_brut REAL, data_angajare TEXT, firma_id INTEGER)''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS facturi_emise (
        id INTEGER PRIMARY KEY AUTOINCREMENT, firma_id INTEGER NOT NULL, numar_factura TEXT NOT NULL,
        data_emiterii TEXT NOT NULL, detalii_servicii TEXT NOT NULL, suma_totala REAL NOT NULL,
        suma_achitata REAL DEFAULT 0, status TEXT DEFAULT 'Neplatita', FOREIGN KEY(firma_id) REFERENCES firme(id))''')
        
    c.execute('''CREATE TABLE IF NOT EXISTS istoric_incasari (
        id INTEGER PRIMARY KEY AUTOINCREMENT, data_incasarii TEXT NOT NULL, client_id INTEGER NOT NULL,
        suma_incasata REAL NOT NULL, metoda_plata TEXT NOT NULL, FOREIGN KEY(client_id) REFERENCES firme(id))''')
        
    # TABEL NOU: Evidența documentelor transmise de clienți
    c.execute('''CREATE TABLE IF NOT EXISTS documente_incarcate (
        id INTEGER PRIMARY KEY AUTOINCREMENT, firma_id INTEGER NOT NULL, nume_fisier_sistem TEXT NOT NULL,
        nume_fisier_original TEXT NOT NULL, data_upload TEXT NOT NULL, tip_document TEXT NOT NULL,
        FOREIGN KEY(firma_id) REFERENCES firme(id))''')
        
    conn.commit()
    conn.close()

init_db()

# --- 2. FUNCȚII AJUTĂTOARE ---
def run_query(query, params=()):
    with sqlite3.connect('tg_financial_v8.db') as conn:
        return pd.read_sql_query(query, conn, params=params)

def execute_query(query, params=()):
    with sqlite3.connect('tg_financial_v8.db') as conn:
        conn.cursor().execute(query, params)
        conn.commit()

def aloca_plata_fifo(firma_id, suma_de_platit):
    facturi_deschise = run_query("SELECT id, suma_totala, suma_achitata FROM facturi_emise WHERE status != 'Platita' AND firma_id=? ORDER BY data_emiterii ASC", (firma_id,))
    suma_ramasa = suma_de_platit
    
    for _, rand in facturi_deschise.iterrows():
        if suma_ramasa <= 0:
            break
        rest_de_plata = rand['suma_totala'] - rand['suma_achitata']
        alocare_curenta = min(rest_de_plata, suma_ramasa)
        noua_suma_achitata = rand['suma_achitata'] + alocare_curenta
        nou_status = 'Platita' if noua_suma_achitata >= rand['suma_totala'] else 'Partial'
        execute_query("UPDATE facturi_emise SET suma_achitata=?, status=? WHERE id=?", (noua_suma_achitata, nou_status, rand['id']))
        suma_ramasa -= alocare_curenta
    return suma_ramasa

def genereaza_pdf_factura(factura_row, client_id):
    furnizor = run_query("SELECT * FROM firme WHERE id=1").iloc[0]
    client = run_query("SELECT * FROM firme WHERE id=?", (client_id,)).iloc[0]
    
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=50, leftMargin=50, topMargin=50, bottomMargin=50)
    elements = []
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle('InvoiceTitle', parent=styles['Heading1'], fontSize=20, alignment=2, spaceAfter=20, textColor=colors.HexColor('#2B6CB0'))
    normal_style = ParagraphStyle('InvoiceNormal', parent=styles['Normal'], fontSize=10, leading=14)
    
    elements.append(Paragraph("<b>FACTURA FISCALA DE SERVICII</b>", title_style))
    
    date_f = f"<b>Furnizor:</b> {furnizor['denumire']}<br/><b>CUI:</b> {furnizor['cui']}<br/><b>Reg. Com:</b> {furnizor.get('reg_com', '-')}<br/><b>Sediul:</b> {furnizor.get('adresa', '-')}<br/><b>IBAN:</b> {furnizor.get('iban', '-')}<br/><b>Banca:</b> {furnizor.get('banca', '-')}"
    date_c = f"<b>Client:</b> {client['denumire']}<br/><b>CUI/CIF:</b> {client['cui']}<br/><b>Reg. Com:</b> {client.get('reg_com', '-')}<br/><b>Sediul:</b> {client.get('adresa', '-')}<br/><b>IBAN:</b> {client.get('iban', '-')}<br/><b>Banca:</b> {client.get('banca', '-')}"
    
    tabel_date = Table([[Paragraph(date_f, normal_style), Paragraph(date_c, normal_style)]], colWidths=[250, 250])
    tabel_date.setStyle(TableStyle([('VALIGN', (0,0), (-1,-1), 'TOP')]))
    elements.append(tabel_date)
    elements.append(Spacer(1, 30))
    
    detalii_meta = f"<b>Numar factura:</b> {factura_row['numar_factura']}<br/><b>Data emiterii:</b> {factura_row['data_emiterii']}<br/><b>Status sistem:</b> {factura_row['status'].upper()}"
    elements.append(Paragraph(detalii_meta, normal_style))
    elements.append(Spacer(1, 20))
    
    date_tabel = [
        ["Denumire Servicii Contabile", "Valoare (RON)"],
        [factura_row['detalii_servicii'], f"{factura_row['suma_totala']:.2f}"],
        ["TOTAL DE PLATĂ", f"{factura_row['suma_totala']:.2f} RON"]
    ]
    t = Table(date_tabel, colWidths=[350, 150])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (1,0), colors.HexColor('#2B6CB0')), ('TEXTCOLOR', (0,0), (1,0), colors.white),
        ('ALIGN', (1,0), (1,-1), 'RIGHT'), ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
        ('FONTNAME', (0,-1), (-1,-1), 'Helvetica-Bold'), ('PADDING', (0,0), (-1,-1), 8)
    ]))
    elements.append(t)
    doc.build(elements)
    buffer.seek(0)
    return buffer

# --- 3. CONFIGURARE SESIUNI STREAMLIT ---
st.set_page_config(page_title="TG Financial Suport", layout="wide")

if 'autentificat' not in st.session_state:
    st.session_state.autentificat = False
    st.session_state.user_rol = None
    st.session_state.user_firma_id = None
    st.session_state.username = ""

# --- 4. ECRAN LOGARE ---
# --- 4. ECRAN LOGARE ---
if not st.session_state.autentificat:
    _, col_centru, _ = st.columns([1, 2, 1])
    with col_centru:
        # Adaugă această linie (poți modifica 200 pentru a o face mai mare sau mai mică)
        st.image("logo.png", width=200) 
        
        st.title("🔐 Portal TG Financial Suport")
        st.markdown("---")
        with st.form("login_form"):
            user = st.text_input("Adresă de Email Client / Cont Admin")
            parola = st.text_input("Parolă", type="password")
            if st.form_submit_button("Conectare securizată"):
                res = run_query("SELECT rol, firma_id FROM utilizatori WHERE username=? AND password=?", (user, parola))
                if not res.empty:
                    st.session_state.autentificat = True
                    st.session_state.user_rol = res.iloc[0]['rol']
                    st.session_state.username = user
                    raw_id = res.iloc[0]['firma_id']
                    st.session_state.user_firma_id = int.from_bytes(raw_id, byteorder='little') if isinstance(raw_id, bytes) else int(raw_id)
                    st.rerun()
                else:
                    if user == "dinu" and parola == "admin":
                        execute_query("INSERT INTO firme (denumire, cui, reg_com, adresa, iban, banca) VALUES ('TG Financial Suport SRL', 'RO12345678', 'Jxx/xxxx/xxxx', 'Bucuresti', 'RO00BTRL0000000000000000', 'Banca Transilvania')")
                        execute_query("INSERT INTO utilizatori (username, password, rol, firma_id) VALUES ('dinu', 'admin', 'admin', 1)")
                        st.success("Contul Master Admin a fost inițializat! Apasă din nou pe Conectare.")
                    else:
                        st.error("Date de acces incorecte.")
    st.stop()
# --- CODUL BAREI LATERALE (ZONA COMUNĂ) ---

# Adaugă această linie (se va adapta automat la lățimea barei)
st.sidebar.image("logo.png", use_container_width=True) 

st.sidebar.title(f"👤 {st.session_state.username}")
if st.sidebar.button("Ieșire din cont"):
    st.session_state.autentificat = False
    st.rerun()


# --- 5. INTERFAȚĂ INGINERESCĂ ADMIN ---
if st.session_state.user_rol == 'admin':
    st.header("⚙️ Panou Administrativ Global")
    
    tab_date_f, tab_centralizator, tab_incasari, tab_doc_primite, tab_clienti, tab_facturare = st.tabs([
        "🏢 Datele Firmei Mele", "📊 Centralizator Clienți", "💰 Încasări Portal", "📁 Documente Clienți", "➕ Adaugă Client", "🧾 Emite Facturi"
    ])
    
    with tab_date_f:
        st.subheader("Configurează datele TG Financial reflectate în PDF-uri")
        date_curente = run_query("SELECT * FROM firme WHERE id=1").iloc[0]
        with st.form("editare_date_admin"):
            c1, c2 = st.columns(2)
            admin_den = c1.text_input("Denumire Oficială", value=date_curente['denumire'])
            admin_cui = c2.text_input("CUI / CIF", value=date_curente['cui'])
            c3, c4 = st.columns(2)
            admin_j = c3.text_input("Reg. Comerțului", value=date_curente['reg_com'] if date_curente['reg_com'] else "")
            admin_adresa = c4.text_input("Adresa Sediu Social", value=date_curente['adresa'] if date_curente['adresa'] else "")
            c5, c6 = st.columns(2)
            admin_iban = c5.text_input("Cont IBAN", value=date_curente['iban'] if date_curente['iban'] else "")
            admin_banca = c6.text_input("Banca", value=date_curente['banca'] if date_curente['banca'] else "")
            if st.form_submit_button("Salvează Datele"):
                execute_query("UPDATE firme SET denumire=?, cui=?, reg_com=?, adresa=?, iban=?, banca=? WHERE id=1", (admin_den, admin_cui, admin_j, admin_adresa, admin_iban, admin_banca))
                st.success("Date actualizate cu succes.")

    # TABEL NOU INSTANTANEU REZUMAT VÂNZĂRI/ÎNCASĂRI CLIENT
    with tab_centralizator:
        st.subheader("📊 Situația Financiară a Clienților din Sistem")
        query_centralizator = """
            SELECT f.denumire as 'Nume Client', f.cui as 'CUI / CIF',
                   COALESCE(SUM(fe.suma_totala), 0) as 'Total Facturat (RON)',
                   COALESCE(SUM(fe.suma_achitata), 0) as 'Total Încasat (RON)',
                   (COALESCE(SUM(fe.suma_totala), 0) - COALESCE(SUM(fe.suma_achitata), 0)) as 'Sold Restant (RON)'
            FROM firme f
            LEFT JOIN facturi_emise fe ON f.id = fe.firma_id
            WHERE f.id != 1
            GROUP BY f.id
        """
        centralizator_df = run_query(query_centralizator)
        if not centralizator_df.empty:
            st.dataframe(centralizator_df, width=1200, hide_index=True)
            
            # Sumare metrici globale portofoliu
            t_fact = centralizator_df['Total Facturat (RON)'].sum()
            t_inc = centralizator_df['Total Încasat (RON)'].sum()
            t_rest = centralizator_df['Sold Restant (RON)'].sum()
            
            cm1, cm2, cm3 = st.columns(3)
            cm1.metric("Volum Total Facturat", f"{t_fact:.2f} RON")
            cm2.metric("Total Încasări Business", f"{t_inc:.2f} RON", delta="Încasat în cont")
            cm3.metric("Total Creanțe de Încasat", f"{t_rest:.2f} RON", delta="Restant în piață", delta_color="inverse")
        else:
            st.info("Nu există date comerciale rulate în sistem.")

    with tab_incasari:
        st.subheader("💰 Registru Încasări Online")
        
        # BARA DE CĂUTARE CERUTĂ
        cautare_termen = st.text_input("🔍 Caută tranzacție după numele clientului:")
        
        incasari_df = run_query("""
            SELECT i.id, i.data_incasarii as 'Data Plată', f.denumire as 'Client', 
                   i.suma_incasata as 'Suma (RON)', i.metoda_plata as 'Canal Procesare' 
            FROM istoric_incasari i JOIN firme f ON i.client_id = f.id ORDER BY i.id DESC
        """)
        
        if not incasari_df.empty:
            if cautare_termen:
                incasari_df = incasari_df[incasari_df['Client'].str.contains(cautare_termen, case=False)]
                
            st.dataframe(incasari_df, width=1200, hide_index=True)
            st.metric("Total Rezultat Căutare / Filtru", f"{incasari_df['Suma (RON)'].sum():.2f} RON")
        else:
            st.info("Nicio încasare de procesat.")

    # TABEL NOU PENTRU COMPREHENSIUNE DOCUMENTE TRIMISE DE CLIENȚI
    with tab_doc_primite:
        st.subheader("📁 Arhivă Documente Încărcate de Clienți")
        docs_primite = run_query("""
            SELECT d.id, f.denumire as 'Client', d.tip_document as 'Tip Document', 
                   d.data_upload as 'Data Transmiterii', d.nume_fisier_sistem, d.nume_fisier_original
            FROM documente_incarcate d JOIN firme f ON d.firma_id = f.id ORDER BY d.id DESC
        """)
        
        if not docs_primite.empty:
            for _, r_doc in docs_primite.iterrows():
                with st.container():
                    c_cl, c_tp, c_dt, c_down = st.columns([2, 1.5, 1.5, 1])
                    c_cl.write(f"🏢 **{r_doc['Client']}**")
                    c_tp.write(f"📂 {r_doc['Tip Document']}")
                    c_dt.write(f"⏱️ {r_doc['Data Transmiterii']}")
                    
                    cale_completa = os.path.join(IF_FOLDER, r_doc['nume_fisier_sistem'])
                    if os.path.exists(cale_completa):
                        with open(cale_completa, "rb") as f_bytes:
                            c_down.download_button("📥 Descarcă Fișier", data=f_bytes.read(), file_name=r_doc['nume_fisier_original'], key=f"f_adm_{r_doc['id']}")
                    else:
                        c_down.write("⚠️ Fișier șters local")
                    st.markdown("<hr style='margin: 4px 0;'>", unsafe_allow_html=True)
        else:
            st.info("Niciun document primit din partea clienților până în prezent.")

    with tab_clienti:
        st.subheader("Creează cont cu date complete pentru un client nou")
        with st.form("admin_register_form_complet"):
            st.markdown("**1. Date de Acces în Portal:**")
            col_u1, col_u2 = st.columns(2)
            c_email = col_u1.text_input("Adresă de Email (Utilizator)")
            c_pass = col_u2.text_input("Parolă de acces")
            st.markdown("**2. Date de Facturare:**")
            c_d1, c_d2 = st.columns(2)
            c_denumire = c_d1.text_input("Denumire Oficială Firmă / PFA")
            c_cui = c_d2.text_input("CUI / CIF")
            c_d3, c_d4 = st.columns(2)
            c_j = c_d3.text_input("Reg. Comerțului (Opțional)")
            c_adr = c_d4.text_input("Adresa Sediu (Opțional)")
            c_d5, c_d6 = st.columns(2)
            c_iban = c_d5.text_input("Cont IBAN (Opțional)")
            c_banca = c_d6.text_input("Banca (Opțional)")
            if st.form_submit_button("Generează Cont Client"):
                if c_denumire and c_cui and c_email and c_pass:
                    try:
                        execute_query("INSERT INTO firme (denumire, cui, reg_com, adresa, iban, banca) VALUES (?,?,?,?,?,?)", (c_denumire, c_cui, c_j, c_adr, c_iban, c_banca))
                        noul_id_firma = int(run_query("SELECT id FROM firme WHERE cui=?", (c_cui,)).iloc[0]['id'])
                        execute_query("INSERT INTO utilizatori (username, password, rol, firma_id) VALUES (?, ?, 'client', ?)", (c_email, c_pass, noul_id_firma))
                        st.success(f"✅ Cont generat pentru {c_denumire}!")
                    except Exception as e:
                        st.error("Eroare: CUI-ul sau Emailul există deja.")
                else:
                    st.warning("Completați câmpurile obligatorii.")

    with tab_facturare:
        st.subheader("Emite Factură")
        lista_clienti = run_query("SELECT id, denumire FROM firme WHERE id != 1") 
        if not lista_clienti.empty:
            optiuni_clienti = {row['denumire']: row['id'] for idx, row in lista_clienti.iterrows()}
            with st.form("form_emitere_factura"):
                client_selectat = st.selectbox("Selectează Clientul", list(optiuni_clienti.keys()))
                id_c = optiuni_clienti[client_selectat]
                c1, c2, c3 = st.columns(3)
                nr_factura = c1.text_input("Număr Factură")
                data_f = c2.date_input("Data Emiterii")
                suma_f = c3.number_input("Valoare (RON)", min_value=1.0)
                detalii = st.selectbox("Servicii", ["Pachet Basic Contabilitate", "Pachet Advanced Contabilitate", "Consultanta Financiara", "Servicii Declaratii"])
                if st.form_submit_button("Emite Factura"):
                    execute_query("INSERT INTO facturi_emise (firma_id, numar_factura, data_emiterii, detalii_servicii, suma_totala) VALUES (?,?,?,?,?)", (id_c, nr_factura, str(data_f), detalii, suma_f))
                    st.success("✅ Factură publicată în portal.")

# --- 6. INTERFAȚĂ MODULOASĂ CLIENT (CU INTEGRĂRI COMPLETE) ---
elif st.session_state.user_rol == 'client':
    nume_firma = run_query("SELECT denumire FROM firme WHERE id=?", (st.session_state.user_firma_id,)).iloc[0]['denumire']
    st.header(f"🏛️ Portal Financiar: {nume_firma}")
    
    df_facturi = run_query("SELECT * FROM facturi_emise WHERE firma_id=? ORDER BY data_emiterii DESC", (st.session_state.user_firma_id,))
    total_facturat = df_facturi['suma_totala'].sum() if not df_facturi.empty else 0
    total_achitat = df_facturi['suma_achitata'].sum() if not df_facturi.empty else 0
    rest_de_plata = total_facturat - total_achitat
    
    c_m1, c_m2, c_m3 = st.columns(3)
    c_m1.metric("Total Facturat", f"{total_facturat:.2f} RON")
    c_m2.metric("Sume Achitate", f"{total_achitat:.2f} RON", delta="La zi")
    c_m3.metric("Sold Restant", f"{rest_de_plata:.2f} RON", delta="Obligație plată", delta_color="inverse")
    st.markdown("---")
    
    col_stanga, col_dreapta = st.columns([2, 1])
    
    with col_stanga:
        # SECȚIUNE FACTURI EXHAUSTIVE
        st.subheader("🧾 Facturile Mele de Servicii")
        if not df_facturi.empty:
            for idx, row in df_facturi.iterrows():
                with st.container():
                    c_nr, c_det, c_tot, c_st, c_pdf = st.columns([1, 2, 1, 1, 1])
                    c_nr.write(f"**{row['numar_factura']}**\n\n{row['data_emiterii']}")
                    c_det.write(f"{row['detalii_servicii']}")
                    c_tot.write(f"{row['suma_totala']:.2f} RON\n\n*(Rest: {(row['suma_totala'] - row['suma_achitata']):.2f})*")
                    status_curent = row['status']
                    color = 'green' if status_curent == 'Platita' else 'orange' if status_curent == 'Partial' else 'red'
                    c_st.markdown(f"<span style='color:{color}; font-weight:bold;'>{status_curent}</span>", unsafe_allow_html=True)
                    pdf_data = genereaza_pdf_factura(row, st.session_state.user_firma_id)
                    c_pdf.download_button(label="📄 Descarcă PDF", data=pdf_data, file_name=f"Factura_{row['numar_factura']}.pdf", mime="application/pdf", key=f"btn_{row['id']}")
                    st.markdown("<hr style='margin: 8px 0;'>", unsafe_allow_html=True)
        else:
            st.info("Nu aveți facturi emise.")

    with col_dreapta:
        # MODUL COMPLET NOU INTERFAȚĂ CLIENT: TRANSMITERE DOCUMENTE JUSTIFICATIVE
        st.subheader("📁 Trimite Acte la Contabilitate")
        st.markdown("<small>Încarcă extrasele de cont, bonurile sau facturile de cheltuieli din luna curentă.</small>", unsafe_allow_html=True)
        
        with st.container():
            tip_selectat = st.selectbox("Tipul documentului", ["Extrase Bancare", "Facturi Furnizori (Intrări)", "Bonuri Combustibil / Diverse", "State/Acte Personal", "Alte Documente"])
            fisier_incarcat = st.file_uploader("Alege fișierul (PDF, Imagini, Excel)", type=["pdf", "png", "jpg", "jpeg", "xlsx", "csv"])
            
            if st.button("🚀 Transmite Document Securizat"):
                if fisier_incarcat is not None:
                    nume_orig = fisier_incarcat.name
                    # Formatăm denumirea internă pentru a evita dublurile în folder
                    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    nume_sistem = f"{timestamp}_{st.session_state.user_firma_id}_{nume_orig}"
                    cale_locatie = os.path.join(IF_FOLDER, nume_sistem)
                    
                    # Salvare fișier fizic pe disc
                    with open(cale_locatie, "wb") as f_scris:
                        f_scris.write(fisier_incarcat.getbuffer())
                    
                    # Înregistrare metadate în baza de date SQL
                    data_ora = datetime.now().strftime("%Y-%m-%d %H:%M")
                    execute_query("INSERT INTO documente_incarcate (firma_id, nume_fisier_sistem, nume_fisier_original, data_upload, tip_document) VALUES (?,?,?,?,?)",
                                  (st.session_state.user_firma_id, nume_sistem, nume_orig, data_ora, tip_selectat))
                    st.success("🎉 Documentul a fost expediat cu succes! Contabilul a fost notificat.")
                else:
                    st.error("Vă rugăm să selectați un fișier valid din calculator sau telefon.")
                    
        st.markdown("---")
        
        st.subheader("💳 Plată Securizată Online")
        if rest_de_plata <= 0:
            st.success("🎉 Sold la zi! Mulțumim.")
        else:
            suma_plata = st.number_input("Suma de plată (RON)", min_value=1.0, max_value=float(rest_de_plata), value=float(rest_de_plata))
            if "aici_vei_pune_cheia_ta" in STRIPE_SECRET_KEY:
                st.warning("⚠️ PROCESATOR ÎN MOD TEST.")
                if st.button("Procesează Plata (Mod Test)"):
                    aloca_plata_fifo(st.session_state.user_firma_id, suma_plata)
                    data_curenta = str(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    execute_query("INSERT INTO istoric_incasari (data_incasarii, client_id, suma_incasata, metoda_plata) VALUES (?,?,?,?)", (data_curenta, st.session_state.user_firma_id, suma_plata, "Stripe-Test"))
                    st.success("Plată test procesată!")
                    st.rerun()
            else:
                if st.button("Generează Link de Plată Real"):
                    try:
                        checkout_session = stripe.checkout.Session.create(
                            payment_method_types=['card'],
                            line_items=[{'price_data': {'currency': 'ron', 'product_data': {'name': f'Servicii TG Financial - {nume_firma}'}, 'unit_amount': int(suma_plata * 100)}, 'quantity': 1}],
                            mode='payment', success_url='https://site.ro/succes', cancel_url='https://site.ro/anulat',
                        )
                        st.markdown(f"**[🔗 Deschide Pagina Plată Stripe]({checkout_session.url})**")
                        aloca_plata_fifo(st.session_state.user_firma_id, suma_plata)
                        execute_query("INSERT INTO istoric_incasari (data_incasarii, client_id, suma_incasata, metoda_plata) VALUES (?,?,?,?)", (str(datetime.now().strftime("%Y-%m-%d %H:%M")), st.session_state.user_firma_id, suma_plata, "Stripe-Card"))
                    except Exception as e:
                        st.error(f"Eroare: {e}")