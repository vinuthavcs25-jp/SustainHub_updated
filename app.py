from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps
from contextlib import contextmanager
from pathlib import Path
from datetime import date
import sqlite3, os, sys, getpass, shutil

app = Flask(__name__)
app.secret_key = os.environ.get('SUSTAINHUB_SECRET_KEY') or 'local-development-only-change-before-deploy'
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,
)
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024
BASE_DIR = Path(__file__).resolve().parent
# Set SUSTAINHUB_DATABASE to a persistent-disk path on your hosting provider.
DB_PATH = Path(os.environ.get('SUSTAINHUB_DATABASE', str(BASE_DIR / 'sustainhub.db')))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
# On first boot with an empty persistent disk, seed it from the supplied project DB.
BUNDLED_DB = BASE_DIR / 'sustainhub.db'
if DB_PATH != BUNDLED_DB and not DB_PATH.exists() and BUNDLED_DB.exists():
    shutil.copy2(BUNDLED_DB, DB_PATH)
UPLOAD_DIR = Path(os.environ.get('SUSTAINHUB_UPLOAD_DIR', str(BASE_DIR / 'uploads')))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ALLOWED_DOCS = {'pdf', 'png', 'jpg', 'jpeg'}

@contextmanager
def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def initialize_db():
    with get_db() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,email TEXT NOT NULL UNIQUE COLLATE NOCASE,password_hash TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'user',created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
        c.execute('''CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,name TEXT NOT NULL,category TEXT NOT NULL,item_condition TEXT NOT NULL,purpose TEXT NOT NULL,price REAL,description TEXT NOT NULL,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,expiry_date TEXT,sealed TEXT DEFAULT '',donation_ngo_id INTEGER,donation_status TEXT DEFAULT '',FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE SET NULL,FOREIGN KEY(donation_ngo_id) REFERENCES ngos(id) ON DELETE SET NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS item_requests(id INTEGER PRIMARY KEY AUTOINCREMENT,item_id INTEGER NOT NULL,requester_id INTEGER NOT NULL,message TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'Pending',created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE,FOREIGN KEY(requester_id) REFERENCES users(id) ON DELETE CASCADE)''')
        c.execute('''CREATE TABLE IF NOT EXISTS ngos(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL UNIQUE,ngo_name TEXT NOT NULL,registration_number TEXT NOT NULL,address TEXT NOT NULL,contact_person TEXT NOT NULL,phone TEXT NOT NULL,certificate_file TEXT,status TEXT NOT NULL DEFAULT 'Pending',created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE)''')
        # Direct NGO donation records are separate from ordinary item requests.
        c.execute('''CREATE TABLE IF NOT EXISTS ngo_donations(id INTEGER PRIMARY KEY AUTOINCREMENT,item_id INTEGER NOT NULL,donor_id INTEGER NOT NULL,ngo_id INTEGER NOT NULL,message TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'Pending',created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY(item_id) REFERENCES items(id) ON DELETE CASCADE,FOREIGN KEY(donor_id) REFERENCES users(id) ON DELETE CASCADE,FOREIGN KEY(ngo_id) REFERENCES ngos(id) ON DELETE CASCADE)''')
        item_cols={r['name'] for r in c.execute('PRAGMA table_info(items)')}
        for col, definition in [('expiry_date','TEXT'),('sealed',"TEXT DEFAULT ''"),('donation_ngo_id','INTEGER'),('donation_status',"TEXT DEFAULT ''")]:
            if col not in item_cols: c.execute(f'ALTER TABLE items ADD COLUMN {col} {definition}')
        if 'item_condition' not in item_cols:
            c.execute('ALTER TABLE items ADD COLUMN item_condition TEXT')
            if 'condition' in item_cols: c.execute("UPDATE items SET item_condition='Good' WHERE item_condition IS NULL")

def role_home(role):
    return {'admin':'admin_dashboard','ngo':'ngo_dashboard','user':'dashboard'}.get(role,'home')

def login_required(fn):
    @wraps(fn)
    def w(*a,**k):
        if not session.get('user_id'): return redirect(url_for('login', role='user', next=request.path))
        return fn(*a,**k)
    return w

def role_required(role):
    def deco(fn):
        @wraps(fn)
        def w(*a,**k):
            if not session.get('user_id'): return redirect(url_for('login', role=role))
            if session.get('role') != role:
                flash('You do not have permission to view that page.','error'); return redirect(url_for('dashboard'))
            if role == 'ngo':
                with get_db() as c: n=c.execute('SELECT status FROM ngos WHERE user_id=?',(session['user_id'],)).fetchone()
                if not n or n['status'] != 'Approved': return redirect(url_for('ngo_status'))
            return fn(*a,**k)
        return w
    return deco

@app.context_processor
def inject_user():
    u=None
    if session.get('user_id'):
        with get_db() as c:
            r=c.execute('SELECT id,name,email,role FROM users WHERE id=?',(session['user_id'],)).fetchone()
            u=dict(r) if r else None
    return {'logged_in_user':u}

@app.route('/')
def home(): return render_template('index.html')

@app.route('/register',methods=['GET','POST'])
def register():
    if request.method=='POST':
        name=request.form.get('name','').strip(); email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        if len(name)<2 or '@' not in email or len(pw)<8: flash('Enter a valid name and email. Password must be at least 8 characters.','error')
        else:
            try:
                with get_db() as c: c.execute("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'user')",(name,email,generate_password_hash(pw)))
                flash('Account created. Please log in.','success'); return redirect(url_for('login',role='user'))
            except sqlite3.IntegrityError: flash('That email is already registered.','error')
    return render_template('register.html')

@app.route('/ngo/register',methods=['GET','POST'])
def ngo_register():
    if request.method=='POST':
        name=request.form.get('ngo_name','').strip(); email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        reg=request.form.get('registration_number','').strip(); address=request.form.get('address','').strip(); contact=request.form.get('contact_person','').strip(); phone=request.form.get('phone','').strip(); f=request.files.get('certificate')
        if not all([name,email,pw,reg,address,contact,phone]) or '@' not in email or len(pw)<8: flash('Complete all fields. Password must be at least 8 characters.','error')
        elif not f or not f.filename or '.' not in f.filename or f.filename.rsplit('.',1)[1].lower() not in ALLOWED_DOCS: flash('Upload a PDF, JPG or PNG registration certificate.','error')
        else:
            saved=None
            try:
                with get_db() as c:
                    cur=c.execute("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'ngo')",(name,email,generate_password_hash(pw))); uid=cur.lastrowid
                    saved=f"ngo_{uid}_{secure_filename(f.filename)}"; f.save(UPLOAD_DIR/saved)
                    c.execute('INSERT INTO ngos(user_id,ngo_name,registration_number,address,contact_person,phone,certificate_file) VALUES(?,?,?,?,?,?,?)',(uid,name,reg,address,contact,phone,saved))
                flash('NGO application submitted. Admin approval is required before NGO login.','success'); return redirect(url_for('login',role='ngo'))
            except sqlite3.IntegrityError:
                if saved and (UPLOAD_DIR/saved).exists(): (UPLOAD_DIR/saved).unlink()
                flash('That email is already registered.','error')
    return render_template('ngo_register.html')

@app.route('/login',methods=['GET','POST'])
def login():
    role=request.args.get('role') or request.form.get('role') or 'user'
    if role not in ('user','ngo','admin'): role='user'
    if request.method=='POST':
        email=request.form.get('email','').strip().lower(); pw=request.form.get('password','')
        with get_db() as c:
            u=c.execute('SELECT * FROM users WHERE email=? COLLATE NOCASE',(email,)).fetchone()
            ngo=c.execute('SELECT status FROM ngos WHERE user_id=?',(u['id'],)).fetchone() if u and u['role']=='ngo' else None
        if u and check_password_hash(u['password_hash'],pw) and u['role']==role:
            session.clear(); session.update(user_id=u['id'],name=u['name'],role=u['role'])
            if role=='ngo' and (not ngo or ngo['status']!='Approved'): return redirect(url_for('ngo_status'))
            return redirect(url_for(role_home(role)))
        flash(f'Invalid {role} login. Check your email, password and account type.','error')
    return render_template('login.html',role=role)

@app.route('/logout',methods=['POST'])
def logout(): session.clear(); flash('You have been logged out.','success'); return redirect(url_for('home'))

@app.route('/ngo/status')
@login_required
def ngo_status():
    if session.get('role')!='ngo': return redirect(url_for('home'))
    with get_db() as c: n=c.execute('SELECT * FROM ngos WHERE user_id=?',(session['user_id'],)).fetchone()
    return render_template('ngo_status.html',ngo=dict(n) if n else None)

@app.route('/browse')
def browse():
    with get_db() as c:
        # Keep every published item visible in the marketplace. Accepted items
        # remain visible for transparency, but are marked unavailable to request.
        items=c.execute('''SELECT i.*,u.name AS owner_name,n.ngo_name,
            CASE WHEN COALESCE(i.donation_status,'')='Accepted'
                   OR EXISTS (SELECT 1 FROM item_requests ar WHERE ar.item_id=i.id AND ar.status='Accepted')
                 THEN 1 ELSE 0 END AS request_closed
            FROM items i
            LEFT JOIN users u ON u.id=i.user_id
            LEFT JOIN ngos n ON n.id=i.donation_ngo_id
            ORDER BY i.id DESC''').fetchall()
        requested=set()
        if session.get('user_id'):
            requested={r['item_id'] for r in c.execute("SELECT item_id FROM item_requests WHERE requester_id=? AND status IN ('Pending','Accepted')",(session['user_id'],)).fetchall()}
    return render_template('browse.html',items=[dict(x) for x in items],requested=requested)

@app.route('/item/<int:item_id>/request',methods=['POST'])
@role_required('user')
def request_item(item_id):
    message=request.form.get('message','').strip()[:500]
    with get_db() as c:
        item=c.execute("SELECT id,user_id,donation_status FROM items WHERE id=? AND COALESCE(donation_status,'') != 'Accepted' AND NOT EXISTS (SELECT 1 FROM item_requests ar WHERE ar.item_id=items.id AND ar.status='Accepted')",(item_id,)).fetchone()
        if not item:
            flash('This item is no longer available.','error')
        elif item['user_id']==session['user_id']:
            flash('You cannot request your own item.','error')
        else:
            existing=c.execute("SELECT id FROM item_requests WHERE item_id=? AND requester_id=? AND status IN ('Pending','Accepted')",(item_id,session['user_id'])).fetchone()
            if existing: flash('You already have an active request for this item.','info')
            else:
                c.execute('INSERT INTO item_requests(item_id,requester_id,message) VALUES(?,?,?)',(item_id,session['user_id'],message))
                flash('Your request has been sent to the item owner.','success')
    return redirect(url_for('browse'))

@app.route('/item-request/<int:request_id>/decision',methods=['POST'])
@role_required('user')
def decide_item_request(request_id):
    decision=request.form.get('decision')
    if decision not in ('Accepted','Rejected'):
        flash('Invalid request decision.','error')
    else:
        with get_db() as c:
            row=c.execute('''SELECT r.id,r.status FROM item_requests r JOIN items i ON i.id=r.item_id WHERE r.id=? AND i.user_id=?''',(request_id,session['user_id'])).fetchone()
            if not row: flash('Request not found or you are not the item owner.','error')
            elif row['status']!='Pending': flash('This request has already been reviewed.','info')
            else:
                c.execute('UPDATE item_requests SET status=? WHERE id=?',(decision,request_id))
                flash(f'Request {decision.lower()}.','success')
    return redirect(url_for('dashboard')+'#incoming')

@app.route('/item/<int:item_id>/delete',methods=['POST'])
@role_required('user')
def delete_item(item_id):
    with get_db() as c:
        item=c.execute('SELECT id FROM items WHERE id=? AND user_id=?',(item_id,session['user_id'])).fetchone()
        if not item: flash('Item not found or you do not own it.','error')
        else:
            c.execute('DELETE FROM items WHERE id=?',(item_id,))
            flash('Your published item has been deleted.','success')
    return redirect(url_for('dashboard'))

@app.route('/share-item',methods=['GET','POST'])
@role_required('user')
def share_item():
    with get_db() as c: ngos=c.execute("SELECT id,ngo_name,address FROM ngos WHERE status='Approved' ORDER BY ngo_name").fetchall()
    if request.method=='POST':
        name=request.form.get('name','').strip(); cat=request.form.get('category','').strip(); cond=request.form.get('item_condition','').strip(); purpose=request.form.get('purpose','').strip(); desc=request.form.get('description','').strip(); ngo_id=request.form.get('ngo_id') or None; price=request.form.get('price') or None
        if not all([name,cat,cond,purpose,desc]): flash('Please complete all required fields.','error')
        elif purpose=='Donate directly to an NGO' and not ngo_id: flash('Select an approved NGO for direct donation.','error')
        else:
            try:
                price_val=float(price) if price else None
                with get_db() as c:
                    if ngo_id:
                        approved=c.execute("SELECT id FROM ngos WHERE id=? AND status='Approved'",(ngo_id,)).fetchone()
                        if not approved: raise ValueError('Selected NGO is not approved.')
                    cur=c.execute('''INSERT INTO items(user_id,name,category,item_condition,purpose,price,description,donation_ngo_id,donation_status) VALUES(?,?,?,?,?,?,?,?,?)''',(session['user_id'],name,cat,cond,purpose,price_val,desc,ngo_id,'Pending' if ngo_id else ''))
                    if ngo_id: c.execute('INSERT INTO ngo_donations(item_id,donor_id,ngo_id,message) VALUES(?,?,?,?)',(cur.lastrowid,session['user_id'],ngo_id,desc))
                flash('Item published. The selected NGO has received your donation request.' if ngo_id else 'Item published successfully.','success'); return redirect(url_for('dashboard'))
            except (ValueError,sqlite3.IntegrityError) as e: flash(str(e) or 'Could not publish item.','error')
    return render_template('share_item.html',ngos=[dict(x) for x in ngos])

@app.route('/dashboard')
@role_required('user')
def dashboard():
    with get_db() as c:
        mine=c.execute('SELECT * FROM items WHERE user_id=? ORDER BY id DESC',(session['user_id'],)).fetchall()
        donations=c.execute('''SELECT d.*,i.name AS item_name,n.ngo_name,n.phone,n.address FROM ngo_donations d JOIN items i ON i.id=d.item_id JOIN ngos n ON n.id=d.ngo_id WHERE d.donor_id=? ORDER BY d.id DESC''',(session['user_id'],)).fetchall()
        requests=c.execute('''SELECT r.*,i.name AS item_name,u.name AS donor_name FROM item_requests r JOIN items i ON i.id=r.item_id LEFT JOIN users u ON u.id=i.user_id WHERE r.requester_id=? ORDER BY r.id DESC''',(session['user_id'],)).fetchall()
        incoming=c.execute('''SELECT r.*,i.name AS item_name,u.name AS requester_name,u.email AS requester_email FROM item_requests r JOIN items i ON i.id=r.item_id JOIN users u ON u.id=r.requester_id WHERE i.user_id=? ORDER BY r.id DESC''',(session['user_id'],)).fetchall()
    return render_template('dashboard.html',items=[dict(x) for x in mine],donations=[dict(x) for x in donations],requests=[dict(x) for x in requests],incoming=[dict(x) for x in incoming])

@app.route('/ngo/dashboard')
@role_required('ngo')
def ngo_dashboard():
    with get_db() as c:
        ngo=c.execute('SELECT * FROM ngos WHERE user_id=?',(session['user_id'],)).fetchone()
        donations=c.execute('''SELECT d.*,i.name AS item_name,i.category,i.item_condition,i.description,u.name AS donor_name,u.email AS donor_email FROM ngo_donations d JOIN items i ON i.id=d.item_id JOIN users u ON u.id=d.donor_id WHERE d.ngo_id=? ORDER BY d.id DESC''',(ngo['id'],)).fetchall()
        requests=c.execute('''SELECT r.*,i.name AS item_name,u.name AS requester_name FROM item_requests r JOIN items i ON i.id=r.item_id JOIN users u ON u.id=r.requester_id WHERE r.requester_id=? ORDER BY r.id DESC''',(session['user_id'],)).fetchall()
    return render_template('ngo_dashboard.html',ngo=dict(ngo),donations=[dict(x) for x in donations],requests=[dict(x) for x in requests])

@app.route('/ngo/donation/<int:donation_id>/decision',methods=['POST'])
@role_required('ngo')
def ngo_donation_decision(donation_id):
    status=request.form.get('status')
    if status not in ('Accepted','Rejected'): flash('Invalid donation decision.','error')
    else:
        with get_db() as c:
            row=c.execute('SELECT d.item_id FROM ngo_donations d JOIN ngos n ON n.id=d.ngo_id WHERE d.id=? AND n.user_id=? AND d.status="Pending"',(donation_id,session['user_id'])).fetchone()
            if row:
                c.execute('UPDATE ngo_donations SET status=? WHERE id=?',(status,donation_id)); c.execute('UPDATE items SET donation_status=? WHERE id=?',(status,row['item_id']))
                flash(f'Donation {status.lower()}.','success')
            else: flash('Pending donation not found.','error')
    return redirect(url_for('ngo_dashboard'))

@app.route('/admin')
@role_required('admin')
def admin_dashboard():
    with get_db() as c:
        users=c.execute('SELECT id,name,email,role,created_at FROM users ORDER BY id DESC').fetchall()
        ngos=c.execute('SELECT n.*,u.email FROM ngos n JOIN users u ON u.id=n.user_id ORDER BY n.id DESC').fetchall()
        donations=c.execute('''SELECT d.*,i.name AS item_name,n.ngo_name,u.name AS donor_name FROM ngo_donations d JOIN items i ON i.id=d.item_id JOIN ngos n ON n.id=d.ngo_id JOIN users u ON u.id=d.donor_id ORDER BY d.id DESC''').fetchall()
        items=c.execute('SELECT i.*,u.name AS owner_name FROM items i LEFT JOIN users u ON u.id=i.user_id ORDER BY i.id DESC').fetchall()
    return render_template('admin.html',users=[dict(x) for x in users],ngos=[dict(x) for x in ngos],donations=[dict(x) for x in donations],items=[dict(x) for x in items])

@app.route('/admin/ngo/<int:ngo_id>/decision',methods=['POST'])
@role_required('admin')
def admin_ngo_decision(ngo_id):
    status=request.form.get('status')
    if status not in ('Approved','Rejected'): flash('Invalid status.','error')
    else:
        with get_db() as c: c.execute('UPDATE ngos SET status=? WHERE id=?',(status,ngo_id))
        flash(f'NGO {status.lower()}.','success')
    return redirect(url_for('admin_dashboard'))

@app.route('/uploads/<path:filename>')
@role_required('admin')
def private_upload(filename): return send_from_directory(UPLOAD_DIR,filename,as_attachment=True)

@app.route('/api/items',methods=['GET'])
def api_items():
    with get_db() as c: rows=c.execute('SELECT i.*,u.name AS owner_name,n.ngo_name FROM items i LEFT JOIN users u ON u.id=i.user_id LEFT JOIN ngos n ON n.id=i.donation_ngo_id ORDER BY i.id DESC').fetchall()
    return jsonify([dict(r) for r in rows])

def create_admin():
    initialize_db(); print('Create SustainHub admin account.'); name=input('Admin name: ').strip(); email=input('Admin email: ').strip().lower(); pw=getpass.getpass('Admin password (minimum 8 characters): ')
    if len(name)<2 or '@' not in email or len(pw)<8: print('Invalid details.'); return
    try:
        with get_db() as c: c.execute("INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'admin')",(name,email,generate_password_hash(pw)))
        print('Admin created. Start with: python app.py')
    except sqlite3.IntegrityError: print('That email already exists.')

# Initialize the schema on import too: production WSGI servers (Gunicorn) import app.py
# instead of executing it as a script.
initialize_db()

if __name__=='__main__':
    if '--create-admin' in sys.argv:
        create_admin()
    else:
        app.run(host='0.0.0.0', port=int(os.environ.get('PORT', '5000')), debug=False)
