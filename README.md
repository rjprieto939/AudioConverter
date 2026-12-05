# 🎵 AudioConverter

Aplicación de escritorio para **Windows** que convierte enlaces de videos en línea a **audio de alta calidad** (MP3, M4A o WAV) y **elimina automáticamente anuncios, patrocinios e intros/outros promocionales** gracias a SponsorBlock.

Es un único archivo **`AudioConverter.exe`**: no necesita instalar Python, FFmpeg ni configurar el PATH.

---

## ✨ Características

- Interfaz moderna en modo oscuro (CustomTkinter), sin publicidad.
- Botón **📋 Pegar** para pegar el enlace desde el portapapeles.
- Formatos: **MP3**, **M4A** (AAC) y **WAV** (sin pérdida).
- Calidad: **128**, **192** o **320 kbps** (en WAV no aplica).
- Carpeta de destino elegible (por defecto, tu carpeta **Descargas**).
- Barra de progreso real con porcentaje, velocidad y tiempo restante.
- Botón **Cancelar** y botón **📂 Abrir carpeta** al terminar (deja el archivo seleccionado).
- La descarga corre en un hilo secundario: la ventana nunca queda en «(No responde)».
- FFmpeg viene incluido dentro del `.exe` y no abre ventanas negras de consola.
- SponsorBlock elimina: patrocinios, autopromoción, intros, outros/créditos, recordatorios de suscripción, avances/resúmenes, relleno, saludos y secciones sin música en videos musicales.

> SponsorBlock funciona con **YouTube** (es una base de datos colaborativa: si nadie ha marcado los segmentos de un video, ese video se descarga completo). El resto de sitios compatibles con yt-dlp se convierten igual, pero sin recorte de anuncios.

---

## 📁 Estructura del proyecto

```
AudioConverter/
├── .github/
│   └── workflows/
│       └── build-windows.yml   ← compila el .exe en GitHub
├── .gitignore
├── README.md
├── app.py                      ← la aplicación
└── requirements.txt
```

---

## 🚀 Guía paso a paso: subir el proyecto desde la web de GitHub

No necesitas instalar Git ni nada en tu PC.

### 1. Crear el repositorio

1. Entra en <https://github.com> e inicia sesión.
2. Arriba a la derecha pulsa **`+`** → **New repository**.
3. En **Repository name** escribe `AudioConverter`.
4. Elige **Public** (los minutos de Actions son ilimitados y gratis en repos públicos) o **Private** (también gratis, con un límite mensual de minutos que este proyecto no llega a agotar con un uso normal).
5. **No** marques «Add a README file».
6. Pulsa **Create repository**.

### 2. Subir `app.py`, `requirements.txt`, `README.md` y `.gitignore`

1. En la página del repositorio recién creado, pulsa el enlace **uploading an existing file**
   (o, si ya hay archivos: **Add file** → **Upload files**).
2. Arrastra los 4 archivos a la zona de subida.
   > 💡 Windows oculta los archivos que empiezan por punto. Si no ves `.gitignore`, en el Explorador activa **Vista → Mostrar → Elementos ocultos**.
3. Abajo, en **Commit changes**, deja seleccionado **Commit directly to the `main` branch** y pulsa **Commit changes**.

### 3. Crear el workflow (`.github/workflows/build-windows.yml`)

La forma más segura es crearlo escribiendo la ruta, porque la carpeta `.github` suele quedar oculta al arrastrar:

1. Pulsa **Add file** → **Create new file**.
2. En el cuadro del nombre escribe exactamente:
   ```
   .github/workflows/build-windows.yml
   ```
   (al escribir cada `/` GitHub crea la carpeta automáticamente).
3. Copia y pega todo el contenido de `build-windows.yml`.
4. Pulsa **Commit changes…** → **Commit changes**.

En cuanto guardes este archivo, GitHub empezará a compilar el `.exe` automáticamente.

### 4. Dar permiso de escritura al workflow (solo para Releases)

El Artifact funciona sin este paso. Para que también se publique en **Releases**:

1. Pestaña **Settings** → menú izquierdo **Actions** → **General**.
2. En **Workflow permissions** marca **Read and write permissions**.
3. Pulsa **Save**.
4. Ve a **Actions** → **Build Windows EXE** → **Run workflow** → **Run workflow** para recompilar con el permiso ya activo.

---

## ⬇️ Descargar el `.exe` compilado

### Opción A: desde Actions → Artifacts

1. Abre la pestaña **Actions** (arriba, entre *Pull requests* y *Projects*).
2. En la lista de la izquierda pulsa **Build Windows EXE**.
3. Pulsa la ejecución más reciente que tenga el **✅ verde** (tarda unos 4–6 minutos; mientras compila muestra un círculo amarillo 🟡).
4. Baja hasta la sección **Artifacts** al final de la página.
5. Pulsa **AudioConverter-Windows** → se descarga `AudioConverter-Windows.zip`.
6. Descomprime el `.zip` (clic derecho → **Extraer todo**) y obtendrás **`AudioConverter.exe`**.

> Los Artifacts caducan a los 30 días y requieren haber iniciado sesión en GitHub.

### Opción B: desde Releases (enlace permanente)

1. En la página principal del repositorio, columna derecha → **Releases** → **AudioConverter (última compilación…)**.
2. En **Assets** pulsa **AudioConverter.exe** (se descarga directo, sin `.zip`).

---

## 🖥️ Primer uso en Windows

1. Haz doble clic en `AudioConverter.exe`.
   La primera vez tarda unos segundos en abrir (se descomprime en una carpeta temporal).
2. Si aparece **«Windows protegió su PC»** (SmartScreen), es porque el `.exe` no está firmado digitalmente:
   pulsa **Más información** → **Ejecutar de todas formas**.
3. Copia un enlace de video, pulsa **📋 Pegar**, elige formato y calidad, y pulsa **⬇ Convertir a audio**.
4. Al terminar pulsa **📂 Abrir carpeta**.

> Algunos antivirus marcan por error los ejecutables creados con PyInstaller (falso positivo). Si ocurre, puedes enviar el archivo a tu antivirus como falso positivo o restaurarlo desde la cuarentena.

---

## 🔄 Actualizar la aplicación

Cuando un sitio cambie y deje de funcionar, normalmente basta con recompilar para incluir la versión más reciente de yt-dlp:

**Actions** → **Build Windows EXE** → **Run workflow** → **Run workflow**.

Cada cambio que subas a la rama `main` también genera un nuevo `.exe` automáticamente.

---

## 🧑‍💻 Ejecutar desde el código (opcional, para desarrolladores)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Compilar localmente:

```powershell
pyinstaller --noconfirm --clean --onefile --windowed --name AudioConverter --collect-all customtkinter --collect-all imageio_ffmpeg --collect-all yt_dlp app.py
```

El resultado queda en `dist\AudioConverter.exe`.

---

## ⚖️ Uso responsable

Descarga únicamente contenido del que tengas derechos o permiso del autor, y respeta los términos de servicio de cada sitio web.
