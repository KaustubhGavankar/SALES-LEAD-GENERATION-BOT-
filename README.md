# Tathastu B2B Lead Intelligence Portal

A corporate event intelligence platform and lead discovery system designed for luxury resort and venue bookings across India.

---

## 1. Run Locally

Install the dependencies, copy the example environment file, and start the server:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Copy `config/.env.example` to `config/.env` and add API keys if you plan to use
lead discovery. The application defaults to SQLite; set the MySQL variables in
your local `.env` file to use MySQL.

```bash
python server.py
```

Open `http://127.0.0.1:10000/`.

---

## 2. How the System Works

1. **Frontend (`dashboard.html`)**

   - Single-page application written in HTML5, CSS, and vanilla JavaScript.
   - Provides live analytics, lead filters, search, edit modals, venue mapping, CSV exports, and harvester controls.
   - Fully responsive across desktop, tablet, and mobile devices.
2. **Backend Server (`server.py`)**

   - Lightweight Python HTTP server running on port `10000`.
   - Serves static assets and provides REST API endpoints:
     - `GET /api/leads` - List all leads with venue details.
     - `POST /api/leads` - Create a new lead.
     - `PUT /api/leads/<id>` - Update lead status, notes, or venue assignment.
     - `DELETE /api/leads/<id>` - Soft delete a lead.
     - `GET /api/venues` - List all resorts and venue capacities.
     - `POST /api/venues` - Create or update resort details.
     - `GET /api/harvester/status` - Live harvester search status and counter.
     - `POST /api/harvester/start` - Start background lead discovery stream.
     - `POST /api/harvester/stop` - Halt harvester stream.
3. **Database Layer (`db.py`)**

   - Handles connection pooling and queries via `pymysql`.
   - Automatically falls back to SQLite (`tathastu.db`) if MySQL is unavailable.
   - Manages table creation, lead insertion, duplicate prevention, and soft deletes.
4. **Harvester Pipeline (`pipeline.py`)**

   - Queries Google Serper API for corporate summits, offsites, retreats, and annual meets.
   - Scrapes source pages using Jina Reader.
   - Parses company names, delegate counts, dates, and locations.
   - Calculates a quality score (0-100) and writes verified records directly into MySQL.

---

## 3. Managing the Service (PM2 & Python)

The server is kept running continuously in the background using PM2 under the process name `tathastu-portal`.

### Check Process Status

```bash
pm2 status
```

### View Live Server Logs

```bash
pm2 logs tathastu-portal
```

### Restart the Application

```bash
pm2 restart tathastu-portal
```

### Stop the Application

```bash
pm2 stop tathastu-portal
```

### Manual Run (Without PM2)

If you ever need to run the application manually:

```bash
python server.py
```

---

## 4. Environment Variables

Copy `config/.env.example` to `config/.env` and set values for your environment.
Do not commit `.env` files or production credentials.
