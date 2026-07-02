"""
=============================================================
  DETECTOR DE CALIDAD ESTRUCTURAL — Cinta Clasificadora
  Detecta: agujeros y grietas visibles en piezas
  Comunicación: Wi-Fi HTTP hacia ESP32
=============================================================
  REQUISITOS:
    pip install opencv-python numpy requests

  USO:
    1. Cargá el código al ESP32 primero (ver esp32_servidor.ino)
    2. Poné la IP de tu ESP32 en ESP32_IP (abajo)
    3. Ejecutá:  python detector_calidad.py
    4. Presioná 'c' para calibrar con una pieza intacta
    5. Presioná 'q' para salir
=============================================================
"""

import cv2
import numpy as np
import requests
import time
import sys

# ─────────────────────────────────────────
#  CONFIGURACION  EDITA ESTOS VALORES
# ─────────────────────────────────────────

ESP32_IP        = "172.20.10.2"   # IP del ESP32 (verla en Serial Monitor)
CAMARA_INDEX    = 0                 # 0 = primera webcam. Probá 1 o 2 si no funciona
ESPERA_WIFI_SEG = 3                 # Segundos que espera el ESP32 antes de mover el servo

# Umbrales de detección (ajustá durante calibración)
UMBRAL_GRIETAS  = 800
UMBRAL_AGUJEROS = 5000
AREA_MIN_PIEZA  = 15000            # Área mínima para considerar que hay una pieza

# ─────────────────────────────────────────
#  ESTADO GLOBAL
# ─────────────────────────────────────────

modo_calibracion   = False
referencia_bordes  = None           # Imagen de referencia (pieza intacta)
ultimo_resultado   = None
ultimo_envio_t     = 0
COOLDOWN_SEG       = 4              # Segundos mínimos entre clasificaciones


# ─────────────────────────────────────────
#  FUNCIONES DE DETECCION
# ─────────────────────────────────────────

def preprocesar(frame):
    """Convierte el frame a escala de grises, aplica blur y ecualiza."""
    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gris, (5, 5), 0)
    ecualizado = cv2.equalizeHist(blur)
    return ecualizado


def detectar_pieza(frame):
    """
    Devuelve True si hay una pieza en la zona de inspección.
    Usa umbralización simple: si hay suficiente área de objeto distinto al fondo.
    """
    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gris, (7, 7), 0)
    _, umbral = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contornos, _ = cv2.findContours(umbral, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contornos:
        return False
    area_max = max(cv2.contourArea(c) for c in contornos)
    return area_max > AREA_MIN_PIEZA


def detectar_grietas(frame_proc):
    """
    Usa Canny para detectar bordes abruptos (grietas = líneas de alto contraste).
    Devuelve (tiene_grieta: bool, intensidad: int, imagen_debug).
    """
    bordes = cv2.Canny(frame_proc, 50, 150)
    # Dilatamos un poco para conectar bordes cercanos
    kernel = np.ones((3, 3), np.uint8)
    bordes_dilatados = cv2.dilate(bordes, kernel, iterations=1)
    intensidad = int(np.sum(bordes_dilatados > 0))

    # Si tenemos referencia, comparamos contra la pieza intacta
    if referencia_bordes is not None:
        diferencia = cv2.absdiff(bordes_dilatados, referencia_bordes)
        intensidad_extra = int(np.sum(diferencia > 0))
        tiene_grieta = intensidad_extra > UMBRAL_GRIETAS
        return tiene_grieta, intensidad_extra, diferencia
    else:
        tiene_grieta = intensidad > UMBRAL_GRIETAS * 3
        return tiene_grieta, intensidad, bordes_dilatados


def detectar_agujeros(frame_proc):
    """
    Detecta agujeros como regiones oscuras rodeadas de material.
    Devuelve (tiene_agujero: bool, area_total: int, imagen_debug).
    """
    # Invertimos para que los agujeros sean blancos
    _, umbral = cv2.threshold(frame_proc, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # Buscamos contornos (los agujeros son huecos dentro de contornos)
    contornos, jerarquia = cv2.findContours(
        umbral, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )

    mascara_agujeros = np.zeros_like(frame_proc)
    area_total_agujeros = 0

    if jerarquia is not None:
        for i, contorno in enumerate(contornos):
            # jerarquia[0][i][3] != -1 significa que es un contorno interior (hueco)
            if jerarquia[0][i][3] != -1:
                area = cv2.contourArea(contorno)
                if area > 200:  # Ignora ruido pequeño
                    area_total_agujeros += area
                    cv2.drawContours(mascara_agujeros, [contorno], -1, 255, -1)

    tiene_agujero = area_total_agujeros > UMBRAL_AGUJEROS
    return tiene_agujero, area_total_agujeros, mascara_agujeros


def clasificar(frame):
    """
    Función principal. Devuelve:
      'INTACTA'    → mandar al ESP32: /intacta
      'DEFECTUOSA' → mandar al ESP32: /defectuosa
      None         → no hay pieza, no hacer nada
    """
    if not detectar_pieza(frame):
        return None, {}, None, None

    proc = preprocesar(frame)

    tiene_grieta,  intensidad_grieta,  debug_grieta  = detectar_grietas(proc)
    tiene_agujero, area_agujero,       debug_agujero = detectar_agujeros(proc)

    datos = {
        "grieta":          tiene_grieta,
        "intensidad_grieta": intensidad_grieta,
        "agujero":         tiene_agujero,
        "area_agujero":    area_agujero,
    }

    if tiene_grieta or tiene_agujero:
        resultado = "DEFECTUOSA"
    else:
        resultado = "INTACTA"

    return resultado, datos, debug_grieta, debug_agujero


# ─────────────────────────────────────────
#  COMUNICACIÓN CON ESP32
# ─────────────────────────────────────────

def enviar_al_esp32(resultado):
    """
    Envía GET al ESP32:
      /intacta    → servo gira a posición A
      /defectuosa → servo gira a posición B
    """
    endpoint = "intacta" if resultado == "INTACTA" else "defectuosa"
    url = f"http://{ESP32_IP}/{endpoint}"
    try:
        resp = requests.get(url, timeout=2)
        print(f"  → ESP32 respondió {resp.status_code}: {resp.text.strip()}")
        return True
    except requests.exceptions.ConnectionError:
        print(f"  ✗ No se pudo conectar al ESP32 ({url})")
        print("    Verificá que el ESP32 esté encendido y en la misma red Wi-Fi.")
        return False
    except requests.exceptions.Timeout:
        print("  ✗ ESP32 no respondió a tiempo (timeout 2s)")
        return False


# ─────────────────────────────────────────
#  CALIBRACIÓN
# ─────────────────────────────────────────

def calibrar(frame):
    """Guarda los bordes de una pieza intacta como referencia."""
    global referencia_bordes
    proc = preprocesar(frame)
    bordes = cv2.Canny(proc, 50, 150)
    kernel = np.ones((3, 3), np.uint8)
    referencia_bordes = cv2.dilate(bordes, kernel, iterations=1)
    print("  ✓ Calibración guardada. Ahora el sistema compara contra esta referencia.")


# ─────────────────────────────────────────
#  OVERLAY DE INFORMACIÓN EN PANTALLA
# ─────────────────────────────────────────

def dibujar_overlay(frame, resultado, datos, conectado_esp32):
    h, w = frame.shape[:2]
    overlay = frame.copy()

    # Rectángulo de zona de inspección (centro del frame)
    margen = 60
    cv2.rectangle(overlay,
                  (margen, margen),
                  (w - margen, h - margen),
                  (255, 255, 255), 1)
    cv2.putText(overlay, "ZONA INSPECCION",
                (margen + 5, margen - 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200, 200, 200), 1)

    # Banner de resultado
    if resultado == "INTACTA":
        color = (50, 200, 80)
        texto = "INTACTA"
    elif resultado == "DEFECTUOSA":
        color = (50, 50, 220)
        texto = "DEFECTUOSA"
    else:
        color = (150, 150, 150)
        texto = "Esperando pieza..."

    cv2.rectangle(overlay, (0, 0), (w, 45), color, -1)
    cv2.putText(overlay, texto, (10, 32),
                cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)

    # Indicadores de defectos
    if datos:
        y0 = h - 90
        linea = 22
        cv2.rectangle(overlay, (0, y0 - 5), (w, h), (30, 30, 30), -1)

        grieta_color = (50, 50, 220) if datos.get("grieta") else (100, 200, 100)
        agujero_color = (50, 50, 220) if datos.get("agujero") else (100, 200, 100)

        cv2.putText(overlay,
                    f"Grieta: {'SI' if datos.get('grieta') else 'no'}  "
                    f"(intensidad: {datos.get('intensidad_grieta', 0)})",
                    (10, y0 + linea), cv2.FONT_HERSHEY_SIMPLEX, 0.5, grieta_color, 1)

        cv2.putText(overlay,
                    f"Agujero: {'SI' if datos.get('agujero') else 'no'}  "
                    f"(area: {datos.get('area_agujero', 0):.0f}px)",
                    (10, y0 + linea * 2), cv2.FONT_HERSHEY_SIMPLEX, 0.5, agujero_color, 1)

        esp_txt = f"ESP32 {ESP32_IP}"
        esp_color = (80, 200, 80) if conectado_esp32 else (80, 80, 220)
        cv2.putText(overlay, esp_txt,
                    (10, y0 + linea * 3), cv2.FONT_HERSHEY_SIMPLEX, 0.4, esp_color, 1)

    # Instrucciones
    instrucciones = "[C] Calibrar   [Q] Salir   [R] Reset calibracion"
    cv2.putText(overlay, instrucciones,
                (5, h - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (180, 180, 180), 1)

    # Indicador de calibración
    if referencia_bordes is not None:
        cv2.putText(overlay, "CAL OK", (w - 75, 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (80, 230, 80), 1)
    else:
        cv2.putText(overlay, "SIN CAL", (w - 80, 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (80, 80, 230), 1)

    return cv2.addWeighted(overlay, 0.85, frame, 0.15, 0)


# ─────────────────────────────────────────
#  LOOP PRINCIPAL
# ─────────────────────────────────────────

def main():
    global referencia_bordes, ultimo_resultado, ultimo_envio_t

    print("=" * 55)
    print("  DETECTOR DE CALIDAD ESTRUCTURAL")
    print(f"  ESP32 IP: {ESP32_IP}")
    print(f"  Cámara:   índice {CAMARA_INDEX}")
    print("=" * 55)
    print("  Controles:")
    print("    C → Calibrar con pieza intacta (recomendado)")
    print("    R → Borrar calibración")
    print("    Q → Salir")
    print("=" * 55)

    cap = cv2.VideoCapture(CAMARA_INDEX)
    if not cap.isOpened():
        print(f"\n✗ No se pudo abrir la cámara (índice {CAMARA_INDEX})")
        print("  Probá cambiando CAMARA_INDEX a 1 o 2 en el script.")
        sys.exit(1)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

    conectado_esp32 = False
    resultado_actual = None
    datos_actual = {}

    print("\nCámara abierta. Iniciando detección...\n")

    while True:
        ret, frame = cap.read()
        if not ret:
            print("✗ Error leyendo frame de la cámara.")
            break

        # ── Clasificación ──
        ahora = time.time()
        if (ahora - ultimo_envio_t) >= COOLDOWN_SEG:
            resultado, datos, debug_g, debug_a = clasificar(frame)

            if resultado is not None and resultado != ultimo_resultado:
                print(f"\n{'─'*40}")
                print(f"  Resultado: {resultado}")
                print(f"  Grieta:    {'SÍ' if datos['grieta'] else 'no'} "
                      f"(intensidad {datos['intensidad_grieta']})")
                print(f"  Agujero:   {'SÍ' if datos['agujero'] else 'no'} "
                      f"(área {datos['area_agujero']:.0f}px²)")
                print(f"{'─'*40}")

                conectado_esp32 = enviar_al_esp32(resultado)
                ultimo_resultado = resultado
                ultimo_envio_t = ahora

            resultado_actual = resultado
            datos_actual = datos

            # Mostrar ventanas de debug
            if debug_g is not None:
                cv2.imshow("Debug: Grietas (bordes)", debug_g)
            if debug_a is not None:
                cv2.imshow("Debug: Agujeros (huecos)", debug_a)

        # ── Dibujar overlay ──
        frame_display = dibujar_overlay(frame, resultado_actual, datos_actual, conectado_esp32)
        cv2.imshow("Control de Calidad — Cinta Clasificadora", frame_display)

        # ── Teclas ──
        tecla = cv2.waitKey(1) & 0xFF
        if tecla == ord('q'):
            print("\nSaliendo...")
            break
        elif tecla == ord('c'):
            print("\n  Calibrando con pieza intacta actual...")
            calibrar(frame)
            ultimo_resultado = None  # Fuerza re-clasificación
        elif tecla == ord('r'):
            referencia_bordes = None
            ultimo_resultado = None
            print("\n  Calibración borrada. El sistema usará umbrales absolutos.")

    cap.release()
    cv2.destroyAllWindows()
    print("Programa cerrado.")


if __name__ == "__main__":
    main()
