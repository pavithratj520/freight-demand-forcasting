from flask import Flask, render_template, request, redirect, url_for, session, jsonify, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os, json, io
import pandas as pd
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.secret_key = 'freight_secret_key_2024'
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
ALLOWED_EXTENSIONS = {'csv', 'xlsx', 'xls', 'json', 'tsv'}

# --- In-memory user store (replace with DB in production) ---
users = {}
activity_log = []

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def log_activity(action, user=None):
    activity_log.append({
        'time': datetime.now().strftime('%H:%M:%S'),
        'date': datetime.now().strftime('%Y-%m-%d'),
        'user': user or session.get('user', 'system'),
        'action': action
    })
    if len(activity_log) > 100:
        activity_log.pop(0)

# ── Auth Routes ──────────────────────────────────────────────

@app.route('/')
def index():
    if 'user' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        if username in users and check_password_hash(users[username]['password'], password):
            session['user'] = username
            session['role'] = users[username].get('role', 'user')
            log_activity('Logged in', username)
            return redirect(url_for('dashboard'))
        error = 'Invalid username or password.'
    return render_template('login.html', error=error)

@app.route('/register', methods=['GET', 'POST'])
def register():
    error = None
    success = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        confirm  = request.form.get('confirm', '')
        email    = request.form.get('email', '').strip()
        if not username or not password:
            error = 'Username and password are required.'
        elif password != confirm:
            error = 'Passwords do not match.'
        elif username in users:
            error = 'Username already taken.'
        elif len(password) < 6:
            error = 'Password must be at least 6 characters.'
        else:
            users[username] = {
                'password': generate_password_hash(password),
                'email': email,
                'role': 'user',
                'joined': datetime.now().strftime('%Y-%m-%d %H:%M')
            }
            log_activity(f'New user registered: {username}')
            success = 'Account created! You can now log in.'
    return render_template('register.html', error=error, success=success)

@app.route('/logout')
def logout():
    log_activity('Logged out')
    session.clear()
    return redirect(url_for('login'))

# ── Dashboard ────────────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    dataset_info = session.get('dataset_info', None)
    return render_template('dashboard.html', user=session['user'], dataset_info=dataset_info)

# ── Dataset Upload & Analysis ────────────────────────────────

@app.route('/upload', methods=['POST'])
@login_required
def upload():
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    file = request.files['file']
    if file.filename == '' or not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file type. Allowed: CSV, Excel, JSON, TSV'}), 400

    filename = secure_filename(file.filename)
    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)

    ext = filename.rsplit('.', 1)[1].lower()
    try:
        if ext == 'csv':
            df = None
            for enc in ['utf-8', 'latin-1', 'cp1252']:
                try:
                    df = pd.read_csv(filepath, encoding=enc, on_bad_lines='skip')
                    break
                except UnicodeDecodeError:
                    continue
            if df is None:
                raise ValueError("Could not decode CSV")
        elif ext == 'xlsx':
            df = pd.read_excel(filepath, engine='openpyxl')
        elif ext == 'xls':
            try:
                df = pd.read_excel(filepath, engine='xlrd')
            except Exception:
                df = pd.read_excel(filepath, engine='openpyxl')
        elif ext == 'json':
            try:
                df = pd.read_json(filepath)
            except Exception:
                import json as _json
                with open(filepath, 'r', encoding='utf-8') as f:
                    raw = _json.load(f)
                if isinstance(raw, list):
                    df = pd.json_normalize(raw)
                else:
                    df = pd.DataFrame(raw)
        elif ext == 'tsv':
            df = pd.read_csv(filepath, sep='\t', encoding='utf-8', on_bad_lines='skip')
        else:
            return jsonify({'error': f'Unsupported: {ext}'}), 400
        df.columns = [str(c).strip() for c in df.columns]
        df.dropna(how='all', inplace=True)
        df.dropna(axis=1, how='all', inplace=True)
    except Exception as e:
        return jsonify({'error': f'Could not parse {ext.upper()} file: {str(e)}. Make sure it is not password-protected.'}), 400

    # Store basic info
    cols = df.columns.tolist()
    num_cols = df.select_dtypes(include='number').columns.tolist()
    cat_cols = df.select_dtypes(exclude='number').columns.tolist()

    session['dataset_path'] = filepath
    session['dataset_info'] = {
        'filename': filename,
        'rows': len(df),
        'cols': len(cols),
        'columns': cols,
        'numeric_cols': num_cols,
        'cat_cols': cat_cols
    }

    log_activity(f'Uploaded dataset: {filename}')

    # Auto-generate chart data
    charts = generate_charts(df, num_cols, cat_cols)
    summary = {
        'rows': len(df),
        'cols': len(cols),
        'columns': cols,
        'numeric_cols': num_cols,
        'cat_cols': cat_cols,
        'missing': int(df.isnull().sum().sum()),
        'duplicates': int(df.duplicated().sum()),
        'preview': df.head(5).fillna('').to_dict(orient='records'),
        'charts': charts,
        'stats': df.describe().fillna(0).round(2).to_dict() if num_cols else {}
    }
    return jsonify(summary)

def simple_forecast(series, steps=10):
    """Linear trend forecast using least-squares."""
    import numpy as np
    s = [v for v in series if v is not None]
    if len(s) < 2:
        return []
    x = list(range(len(s)))
    n = len(x)
    sx, sy = sum(x), sum(s)
    sxy = sum(xi*yi for xi,yi in zip(x,s))
    sx2 = sum(xi**2 for xi in x)
    slope = (n*sxy - sx*sy) / (n*sx2 - sx**2 + 1e-9)
    intercept = (sy - slope*sx) / n
    return [round(intercept + slope*(len(s)+i), 4) for i in range(steps)]

def generate_charts(df, num_cols, cat_cols):
    charts = {}

    # ── Detect date/time column for X axis ──
    date_col = None
    for c in df.columns:
        if df[c].dtype == 'object':
            try:
                parsed = pd.to_datetime(df[c], infer_datetime_format=True, errors='coerce')
                if parsed.notna().sum() > len(df) * 0.5:
                    df[c] = parsed
                    date_col = c
                    break
            except Exception:
                pass
        elif 'datetime' in str(df[c].dtype):
            date_col = c
            break

    # ── LINE CHART with forecast ──
    if num_cols:
        y_col = num_cols[0]
        if date_col:
            tmp = df[[date_col, y_col]].dropna().sort_values(date_col).head(200)
            x_vals = tmp[date_col].dt.strftime('%Y-%m-%d').tolist()
            y_vals = tmp[y_col].round(4).tolist()
        else:
            y_vals = df[y_col].dropna().head(200).round(4).tolist()
            x_vals = list(range(1, len(y_vals)+1))

        forecast = simple_forecast(y_vals, steps=10)
        forecast_x = (
            [f'F+{i+1}' for i in range(10)]
            if not date_col else
            [f'Forecast+{i+1}' for i in range(10)]
        )
        charts['line'] = {
            'x_label': date_col if date_col else 'Index',
            'y_label': y_col,
            'x_vals': [str(v) for v in x_vals],
            'data': y_vals,
            'forecast': forecast,
            'forecast_x': forecast_x
        }

    # ── BAR CHART ──
    if len(num_cols) >= 2:
        x_col, y_col = num_cols[0], num_cols[1]
        tmp = df[[x_col, y_col]].dropna().head(50)
        charts['bar'] = {
            'x_label': x_col, 'y_label': y_col,
            'labels': tmp[x_col].round(2).tolist(),
            'data': tmp[y_col].round(4).tolist()
        }
    elif cat_cols and num_cols:
        cx, cy = cat_cols[0], num_cols[0]
        grp = df.groupby(cx)[cy].mean().head(10).round(4)
        charts['bar'] = {
            'x_label': cx, 'y_label': cy,
            'labels': grp.index.tolist(),
            'data': grp.values.tolist()
        }
    elif cat_cols:
        c = cat_cols[0]
        vc = df[c].value_counts().head(10)
        charts['bar'] = {
            'x_label': c, 'y_label': 'Count',
            'labels': vc.index.tolist(),
            'data': vc.values.tolist()
        }

    # ── PIE CHART ──
    if cat_cols:
        c = cat_cols[0]
        vc = df[c].value_counts().head(6)
        charts['pie'] = {'label': c, 'labels': vc.index.tolist(), 'data': vc.values.tolist()}
    elif num_cols:
        col = num_cols[0]
        cut = pd.cut(df[col].dropna(), bins=5)
        vc = cut.value_counts().sort_index()
        charts['pie'] = {'label': col, 'labels': [str(i) for i in vc.index], 'data': vc.values.tolist()}

    # ── SCATTER CHART ──
    if len(num_cols) >= 2:
        xc, yc = num_cols[0], num_cols[1]
        tmp = df[[xc, yc]].dropna().head(300)
        charts['scatter'] = {
            'x_label': xc, 'y_label': yc,
            'data': [{'x': round(r[xc],4), 'y': round(r[yc],4)} for _, r in tmp.iterrows()]
        }

    return charts

@app.route('/download_csv')
@login_required
def download_csv():
    path = session.get('dataset_path')
    if not path or not os.path.exists(path):
        return 'No dataset loaded', 404
    ext = path.rsplit('.', 1)[1].lower()
    if ext == 'csv':
        return send_file(path, as_attachment=True)
    # Convert to CSV
    if ext == 'xlsx':
        df = pd.read_excel(path, engine='openpyxl')
    elif ext == 'xls':
        try:
            df = pd.read_excel(path, engine='xlrd')
        except Exception:
            df = pd.read_excel(path, engine='openpyxl')
    elif ext == 'json':
        df = pd.read_json(path)
    else:
        df = pd.read_csv(path, sep='\t')
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    buf.seek(0)
    return send_file(io.BytesIO(buf.getvalue().encode()), mimetype='text/csv',
                     as_attachment=True, download_name='dataset_export.csv')

@app.route('/api/replot', methods=['POST'])
@login_required
def api_replot():
    body = request.get_json()
    chart_type = body.get('chart')
    x_col = body.get('x')
    y_col = body.get('y')

    path = session.get('dataset_path')
    if not path or not os.path.exists(path):
        return jsonify({'error': 'No dataset loaded'}), 400

    ext = path.rsplit('.', 1)[1].lower()
    try:
        if ext == 'csv':
            df = pd.read_csv(path, on_bad_lines='skip')
        elif ext == 'xlsx':
            df = pd.read_excel(path, engine='openpyxl')
        elif ext == 'xls':
            try:
                df = pd.read_excel(path, engine='xlrd')
            except Exception:
                df = pd.read_excel(path, engine='openpyxl')
        elif ext == 'json':
            df = pd.read_json(path)
        else:
            df = pd.read_csv(path, sep='\t', on_bad_lines='skip')
    except Exception as e:
        return jsonify({'error': str(e)}), 400

    if x_col not in df.columns or y_col not in df.columns:
        return jsonify({'error': f'Column not found: {x_col} or {y_col}'}), 400

    if chart_type == 'line':
        tmp = df[[x_col, y_col]].dropna().head(300)
        y_vals = tmp[y_col].round(4).tolist()
        x_vals = [str(v) for v in tmp[x_col].tolist()]
        forecast = simple_forecast(y_vals, steps=10)
        return jsonify({
            'x_label': x_col, 'y_label': y_col,
            'x_vals': x_vals, 'data': y_vals,
            'forecast': forecast,
            'forecast_x': [f'F+{i+1}' for i in range(10)]
        })

    elif chart_type == 'bar':
        if pd.api.types.is_numeric_dtype(df[x_col]):
            tmp = df[[x_col, y_col]].dropna().head(50)
            return jsonify({
                'x_label': x_col, 'y_label': y_col,
                'labels': tmp[x_col].round(2).tolist(),
                'data': tmp[y_col].round(4).tolist()
            })
        else:
            grp = df.groupby(x_col)[y_col].mean().head(15).round(4)
            return jsonify({
                'x_label': x_col, 'y_label': y_col,
                'labels': grp.index.tolist(),
                'data': grp.values.tolist()
            })

    elif chart_type == 'scatter':
        tmp = df[[x_col, y_col]].dropna().head(300)
        return jsonify({
            'x_label': x_col, 'y_label': y_col,
            'data': [{'x': round(r[x_col],4), 'y': round(r[y_col],4)} for _, r in tmp.iterrows()]
        })

    return jsonify({'error': 'Unknown chart type'}), 400

# ── Real-time Activity API ────────────────────────────────────

@app.route('/api/activity')
@login_required
def api_activity():
    return jsonify({'log': activity_log[-20:][::-1]})

@app.route('/api/users')
@login_required
def api_users():
    return jsonify({'count': len(users), 'users': [
        {'name': k, 'email': v.get('email',''), 'joined': v.get('joined',''), 'role': v.get('role','')}
        for k, v in users.items()
    ]})

if __name__ == '__main__':
    # Create a default admin user
    users['admin'] = {
        'password': generate_password_hash('admin123'),
        'email': 'admin@freight.com',
        'role': 'admin',
        'joined': datetime.now().strftime('%Y-%m-%d %H:%M')
    }
    app.run(debug=True, port=5000)