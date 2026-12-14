from flask import Flask,render_template,request,redirect,url_for,session,flash,send_file,abort
from werkzeug.security import generate_password_hash,check_password_hash
from functools import wraps
from datetime import date,timedelta,datetime
import sqlite3,os,secrets,io
app=Flask(__name__); app.secret_key=os.environ.get('SECRET_KEY','change-this-secret')
DB=os.path.join(os.path.dirname(__file__),'healthcamp.db')
def db():
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c
def init():
 with db() as c:
  c.executescript('''
  CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,email TEXT UNIQUE,phone TEXT,password TEXT,role TEXT);
  CREATE TABLE IF NOT EXISTS doctors(id INTEGER PRIMARY KEY,user_id INTEGER UNIQUE,name TEXT,specialty TEXT,phone TEXT,email TEXT,availability TEXT DEFAULT 'Available',FOREIGN KEY(user_id) REFERENCES users(id));
  CREATE TABLE IF NOT EXISTS camps(id INTEGER PRIMARY KEY,title TEXT,location TEXT,camp_date TEXT,start_time TEXT,end_time TEXT,services TEXT,description TEXT,status TEXT);
  CREATE TABLE IF NOT EXISTS appointments(id INTEGER PRIMARY KEY,receipt_no TEXT UNIQUE,patient_id INTEGER,camp_id INTEGER,doctor_id INTEGER,notes TEXT,status TEXT,created_at TEXT,FOREIGN KEY(patient_id) REFERENCES users(id),FOREIGN KEY(camp_id) REFERENCES camps(id),FOREIGN KEY(doctor_id) REFERENCES doctors(id));
  ''')
  if not c.execute("SELECT id FROM users WHERE email='admin@healthcamp.com'").fetchone():
   c.execute("INSERT INTO users VALUES(NULL,?,?,?,?,?)",('Administrator','admin@healthcamp.com','9999999999',generate_password_hash('Admin@123'),'admin'))
  for name,spec,phone,email in [('Dr. Ananya Rao','General Physician','9876543210','ananya@healthcamp.com'),('Dr. Rahul Shetty','Dentist','9876543211','rahul@healthcamp.com'),('Dr. Meera Nair','Ophthalmologist','9876543212','meera@healthcamp.com')]:
   if not c.execute('SELECT id FROM doctors WHERE email=?',(email,)).fetchone():
    u=c.execute("INSERT INTO users VALUES(NULL,?,?,?,?,?)",(name,email,phone,generate_password_hash('Doctor@123'),'doctor')).lastrowid
    c.execute("INSERT INTO doctors(user_id,name,specialty,phone,email,availability) VALUES(?,?,?,?,?,'Available')",(u,name,spec,phone,email))
  if not c.execute('SELECT id FROM camps').fetchone():
   today=date.today()
   for row in [('Community General Check-up','Community Hall',today+timedelta(days=5),'09:00','13:00','BP, Sugar, General consultation','Free health screening','Upcoming'),('Eye & Dental Care Camp','Government School',today,'09:00','16:00','Eye screening, Dental check-up','Specialist screening','Ongoing'),('Women Wellness Camp','Primary Health Centre',today-timedelta(days=10),'10:00','14:00','General check-up, Counselling','Sample completed camp','Completed')]:
    c.execute('INSERT INTO camps(title,location,camp_date,start_time,end_time,services,description,status) VALUES(?,?,?,?,?,?,?,?)',(row[0],row[1],row[2].isoformat(),*row[3:]))
def role(*roles):
 def dec(fn):
  @wraps(fn)
  def wrap(*a,**k):
   if session.get('role') not in roles: flash('Please sign in to access this portal.','warning'); return redirect(url_for('login'))
   return fn(*a,**k)
  return wrap
 return dec
@app.context_processor
def globals(): return {'year':date.today().year}
@app.route('/')
def home():
 with db() as c:
  camps=c.execute('SELECT * FROM camps ORDER BY camp_date LIMIT 6').fetchall()
  stats=[c.execute("SELECT COUNT(*) FROM users WHERE role='patient'").fetchone()[0],c.execute('SELECT COUNT(*) FROM doctors').fetchone()[0],c.execute('SELECT COUNT(*) FROM camps').fetchone()[0]]
 return render_template('home.html',camps=camps,stats=stats)
@app.route('/register',methods=['GET','POST'])
def register():
 if request.method=='POST':
  f=request.form
  try:
   with db() as c: c.execute("INSERT INTO users VALUES(NULL,?,?,?,?, 'patient')",(f['name'],f['email'].lower(),f['phone'],generate_password_hash(f['password'])))
   flash('Account created. Please log in.','success'); return redirect(url_for('login'))
  except sqlite3.IntegrityError: flash('Email already registered.','danger')
 return render_template('register.html')
@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  with db() as c: u=c.execute('SELECT * FROM users WHERE email=?',(request.form['email'].lower(),)).fetchone()
  if u and check_password_hash(u['password'],request.form['password']):
   session.clear(); session.update(user_id=u['id'],name=u['name'],role=u['role'])
   return redirect(url_for({'admin':'admin','doctor':'doctor','patient':'patient'}[u['role']]))
  flash('Invalid email or password.','danger')
 return render_template('login.html')
@app.route('/logout')
def logout(): session.clear(); return redirect(url_for('home'))
@app.route('/camps')
def camps():
 with db() as c: rows=c.execute("SELECT * FROM camps ORDER BY CASE status WHEN 'Ongoing' THEN 1 WHEN 'Upcoming' THEN 2 WHEN 'Completed' THEN 3 ELSE 4 END,camp_date DESC").fetchall()
 return render_template('camps.html',camps=rows)
@app.route('/patient')
@role('patient')
def patient():
 with db() as c: rows=c.execute('''SELECT a.*,c.title,c.location,c.camp_date,d.name doctor FROM appointments a JOIN camps c ON c.id=a.camp_id LEFT JOIN doctors d ON d.id=a.doctor_id WHERE a.patient_id=? ORDER BY a.id DESC''',(session['user_id'],)).fetchall()
 return render_template('patient.html',appointments=rows)
@app.route('/book/<int:cid>',methods=['GET','POST'])
@role('patient')
def book(cid):
 with db() as c:
  camp=c.execute('SELECT * FROM camps WHERE id=?',(cid,)).fetchone()
  doctors=c.execute("SELECT * FROM doctors WHERE availability!='Unavailable'",).fetchall()
  if not camp: abort(404)
  if camp['status'] not in ('Upcoming','Ongoing'): flash('Bookings are closed.','warning'); return redirect(url_for('camps'))
  if request.method=='POST':
   receipt='HC-'+datetime.now().strftime('%y%m%d')+'-'+secrets.token_hex(3).upper()
   cur=c.execute("INSERT INTO appointments(receipt_no,patient_id,camp_id,doctor_id,notes,status,created_at) VALUES(?,?,?,?,?,'Booked',?)",(receipt,session['user_id'],cid,request.form.get('doctor_id') or None,request.form.get('notes',''),datetime.now().isoformat()))
   return redirect(url_for('receipt',aid=cur.lastrowid))
 return render_template('book.html',camp=camp,doctors=doctors)
@app.route('/receipt/<int:aid>')
@role('patient','admin','doctor')
def receipt(aid):
 with db() as c: a=c.execute('''SELECT a.*,u.name patient,u.email,u.phone,c.title,c.location,c.camp_date,c.start_time,d.name doctor FROM appointments a JOIN users u ON u.id=a.patient_id JOIN camps c ON c.id=a.camp_id LEFT JOIN doctors d ON d.id=a.doctor_id WHERE a.id=?''',(aid,)).fetchone()
 if not a or (session['role']=='patient' and a['patient_id']!=session['user_id']): abort(404)
 from reportlab.lib.pagesizes import A4
 from reportlab.pdfgen import canvas
 b=io.BytesIO(); p=canvas.Canvas(b,pagesize=A4); w,h=A4
 p.setFillColorRGB(.08,.22,.45); p.rect(0,h-90,w,90,fill=1,stroke=0); p.setFillColorRGB(1,1,1); p.setFont('Helvetica-Bold',18); p.drawString(45,h-52,'COMMUNITY HEALTH CAMP RECEIPT')
 y=h-130; p.setFillColorRGB(.1,.1,.1)
 for k,v in [('Receipt',a['receipt_no']),('Patient',a['patient']),('Email',a['email']),('Phone',a['phone']),('Camp',a['title']),('Location',a['location']),('Date',a['camp_date']),('Time',a['start_time']),('Doctor',a['doctor'] or 'To be assigned'),('Status',a['status'])]:
  p.setFont('Helvetica-Bold',10); p.drawString(48,y,k+':'); p.setFont('Helvetica',10); p.drawString(150,y,str(v)); y-=24
 p.save(); b.seek(0); return send_file(b,as_attachment=True,download_name=a['receipt_no']+'.pdf',mimetype='application/pdf')
@app.route('/admin')
@role('admin')
def admin():
 with db() as c:
  stats=[c.execute("SELECT COUNT(*) FROM users WHERE role='patient'").fetchone()[0],c.execute('SELECT COUNT(*) FROM doctors').fetchone()[0],c.execute('SELECT COUNT(*) FROM camps').fetchone()[0],c.execute('SELECT COUNT(*) FROM appointments').fetchone()[0]]
  camps=c.execute('SELECT * FROM camps ORDER BY camp_date DESC').fetchall(); docs=c.execute('SELECT * FROM doctors ORDER BY name').fetchall()
  apps=c.execute('''SELECT a.*,u.name patient,c.title camp,c.camp_date,d.name doctor FROM appointments a JOIN users u ON u.id=a.patient_id JOIN camps c ON c.id=a.camp_id LEFT JOIN doctors d ON d.id=a.doctor_id ORDER BY a.id DESC''').fetchall()
 return render_template('admin.html',stats=stats,camps=camps,doctors=docs,appointments=apps)
@app.route('/admin/camp',methods=['POST'])
@role('admin')
def add_camp():
 f=request.form
 with db() as c: c.execute("INSERT INTO camps(title,location,camp_date,start_time,end_time,services,description,status) VALUES(?,?,?,?,?,?,?,'Upcoming')",(f['title'],f['location'],f['camp_date'],f['start_time'],f['end_time'],f['services'],f.get('description','')))
 flash('Camp added.','success'); return redirect(url_for('admin'))
@app.route('/admin/camp/<int:cid>',methods=['POST'])
@role('admin')
def camp_status(cid):
 s=request.form['status']
 if s not in ['Upcoming','Ongoing','Completed','Cancelled']: abort(400)
 with db() as c: c.execute('UPDATE camps SET status=? WHERE id=?',(s,cid))
 return redirect(url_for('admin'))
@app.route('/admin/doctor',methods=['POST'])
@role('admin')
def add_doctor():
 f=request.form
 try:
  with db() as c:
   uid=c.execute("INSERT INTO users VALUES(NULL,?,?,?,?, 'doctor')",(f['name'],f['email'].lower(),f.get('phone',''),generate_password_hash(f['password']))).lastrowid
   c.execute('INSERT INTO doctors(user_id,name,specialty,phone,email,availability) VALUES(?,?,?,?,?,?)',(uid,f['name'],f['specialty'],f.get('phone',''),f['email'].lower(),f['availability']))
  flash('Doctor login created.','success')
 except sqlite3.IntegrityError: flash('That email already exists.','danger')
 return redirect(url_for('admin'))
@app.route('/admin/doctor/<int:did>',methods=['POST'])
@role('admin')
def doctor_status(did):
 with db() as c: c.execute('UPDATE doctors SET availability=? WHERE id=?',(request.form['availability'],did))
 return redirect(url_for('admin'))
@app.route('/admin/appointment/<int:aid>',methods=['POST'])
@role('admin')
def appt_status(aid):
 with db() as c: c.execute('UPDATE appointments SET status=? WHERE id=?',(request.form['status'],aid))
 return redirect(url_for('admin'))
@app.route('/doctor')
@role('doctor')
def doctor():
 with db() as c:
  d=c.execute('SELECT * FROM doctors WHERE user_id=?',(session['user_id'],)).fetchone()
  apps=c.execute('''SELECT a.*,u.name patient,u.phone,c.title camp,c.location,c.camp_date FROM appointments a JOIN users u ON u.id=a.patient_id JOIN camps c ON c.id=a.camp_id WHERE a.doctor_id=? ORDER BY c.camp_date''',(d['id'],)).fetchall()
 return render_template('doctor.html',doctor=d,appointments=apps)
@app.route('/doctor/availability',methods=['POST'])
@role('doctor')
def doctor_avail():
 with db() as c: c.execute('UPDATE doctors SET availability=? WHERE user_id=?',(request.form['availability'],session['user_id']))
 return redirect(url_for('doctor'))
if __name__=='__main__': init(); app.run(debug=True)
