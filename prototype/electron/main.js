// Electron shell for the monitor. It starts the Python backend (unless one is already
// running on port 8000) and opens the dashboard served by it. Closing the window stops
// the backend it started; a game in progress is already saved in data/events.db.
const { app, BrowserWindow } = require('electron')
const { spawn } = require('child_process')
const path = require('path')
const http = require('http')

const ROOT = path.resolve(__dirname, '..')
const URL = 'http://localhost:8000/'
let backend = null

function ping() {
  return new Promise(res => {
    http.get(URL + 'api/settings/default', r => { r.resume(); res(r.statusCode === 200) }).on('error', () => res(false))
  })
}

async function ensureBackend() {
  if (await ping()) return
  const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  backend = spawn(python, ['-m', 'uvicorn', 'backend.server:app', '--port', '8000'], { cwd: ROOT, stdio: 'inherit' })
  for (let i = 0; i < 40; i++) {
    if (await ping()) return
    await new Promise(r => setTimeout(r, 250))
  }
  throw new Error('Backend did not start on port 8000')
}

async function createWindow() {
  const win = new BrowserWindow({ width: 1500, height: 950, backgroundColor: '#0b1120', title: 'MAS Reliability Monitor' })
  win.setMenuBarVisibility(false)
  try {
    await ensureBackend()
    await win.loadURL(URL)
  } catch (e) {
    await win.loadURL('data:text/html,' + encodeURIComponent(`<body style="background:#0b1120;color:#e2e8f0;font-family:sans-serif;padding:40px"><h2>Could not start the backend</h2><p>${e.message}</p><p>Run <code>pip install -r requirements.txt</code> in the testbed folder, then reopen.</p></body>`))
  }
}

app.whenReady().then(createWindow)
app.on('window-all-closed', () => {
  if (backend) backend.kill()
  app.quit()
})
