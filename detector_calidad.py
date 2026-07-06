import cv2
import numpy as np
import requests
import time
import sys

ESP32_IP       = "172.20.10.2"
CAMARA_INDEX   = 1
UMBRAL_GRIETAS  = 800
UMBRAL_AGUJEROS = 5000
AREA_MIN_PIEZA  = 15000
COOLDOWN_SEG    = 4

referencia_bordes = None
ultimo_resultado  = None
ultimo_envio_t    = 0

def preprocesar(frame):
    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gris, (5, 5), 0)
    return cv2.equalizeHist(blur)

def detectar_pieza(frame):
    gris = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gris, (7, 7), 0)
    _, umbral = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contornos, _ = cv2.findContours(umbral, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contornos:
        return False
    return max(cv2.contourArea(c) for c in contornos) > AREA_MIN_PIEZA

def detectar_grietas(proc):
    bordes = cv2.Canny(proc, 50, 150)
    kernel = np.ones((3, 3), np.uint8)
    dilatado = cv2.dilate(bordes, kernel, iterations=1)
    intensidad = int(np.sum(dilatado > 0))
    if referencia_bordes is not None:
        diff = cv2.absdiff(dilatado, referencia_bordes)
        extra = int(np.sum(diff > 0))
        return extra > UMBRAL_GRIETAS, extra, diff
    return intensidad > UMBRAL_GRIETAS * 3, intensidad, dilatado

def detectar_agujeros(proc):
    _, umbral = cv2.threshold(proc, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contornos, jerarquia = cv2.findContours(umbral, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    mascara = np.zeros_like(proc)
    area_total = 0
    if jerarquia is not None:
        for i, c in enumerate(contornos):
            if jerarquia[0][i][3] != -1:
                area = cv2.contourArea(c)
                if area > 200:
                    area_total += area
                    cv2.drawContours(mascara, [c], -1, 255, -1)
    return area_total > UMBRAL_AGUJEROS, area_total, mascara

def clasificar(frame):
    if not detectar_pieza(frame):
        return None, {}, None, None
    proc = preprocesar(frame)
    tiene_grieta,  ig, dg = detectar_grietas(proc)
    tiene_agujero, ia, da = detectar_agujeros(proc)
    datos = {"grieta": tiene_grieta, "intensidad_grieta": ig,
             "agujero": tiene_agujero, "area_agujero": ia}
    resultado = "DEFECTUOSA" if (tiene_grieta or tiene_agujero) else "INTACTA"
    return resultado, datos, dg, da

def enviar_al_esp32(resultado):
    url = f"http://{ESP32_IP}/{'intacta' if resultado == 'INTACTA' else 'defectuosa'}"
    try:
        resp = requests.get(url, timeout=2)
        print(f"  ESP32: {resp.text.strip()}")
        return True
    except:
        print(f"  No se pudo conectar al ESP32 ({url})")
        return False

def calibrar(frame):
    global referencia_bordes
    proc = preprocesar(frame)
    bordes = cv2.Canny(proc, 50, 150)
    kernel = np.ones((3, 3), np.uint8)
    referencia_bordes = cv2.dilate(bordes, kernel, iterations=1)
    print("  Calibracion guardada.")

def dibujar_overlay(frame, resultado, datos, esp_ok):
    h, w = frame.shape[:2]
    overlay = frame.copy()
    margen = 60
    cv2.rectangle(overlay, (margen, margen), (w-margen, h-margen), (255,255,255), 1)
    cv2.putText(overlay, "ZONA INSPECCION", (margen+5, margen-6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (200,200,200), 1)
    if resultado == "INTACTA":
        color, texto = (50,200,80), "INTACTA"
    elif resultado == "DEFECTUOSA":
        color, texto = (50,50,220), "DEFECTUOSA"
    else:
        color, texto = (150,150,150), "Esperando pieza..."
    cv2.rectangle(overlay, (0,0), (w,45), color, -1)
    cv2.putText(overlay, texto, (10,32), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255,255,255), 2)
    if datos:
        y0 = h - 90
        cv2.rectangle(overlay, (0,y0-5), (w,h), (30,30,30), -1)
        cg = (50,50,220) if datos.get("grieta") else (100,200,100)
        ca = (50,50,220) if datos.get("agujero") else (100,200,100)
        cv2.putText(overlay, f"Grieta: {'SI' if datos.get('grieta') else 'no'} ({datos.get('intensidad_grieta',0)})",
                    (10,y0+22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, cg, 1)
        cv2.putText(overlay, f"Agujero: {'SI' if datos.get('agujero') else 'no'} ({datos.get('area_agujero',0):.0f}px)",
                    (10,y0+44), cv2.FONT_HERSHEY_SIMPLEX, 0.5, ca, 1)
        cv2.putText(overlay, f"ESP32 {ESP32_IP}",
                    (10,y0+66), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (80,200,80) if esp_ok else (80,80,220), 1)
    cv2.putText(overlay, "[C] Calibrar  [R] Reset  [Q] Salir",
                (5,h-8), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (180,180,180), 1)
    cal_txt = "CAL OK" if referencia_bordes is not None else "SIN CAL"
    cal_col = (80,230,80) if referencia_bordes is not None else (80,80,230)
    cv2.putText(overlay, cal_txt, (w-80,20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, cal_col, 1)
    return cv2.addWeighted(overlay, 0.85, frame, 0.15, 0)

def main():
    global referencia_bordes, ultimo_resultado, ultimo_envio_t
    print("="*50)
    print("  DETECTOR DE CALIDAD — Cinta Clasificadora")
    print(f"  ESP32: {ESP32_IP}  |  Camara: {CAMARA_INDEX}")
    print("  C=Calibrar  R=Reset  Q=Salir")
    print("="*50)
    cap = cv2.VideoCapture(CAMARA_INDEX)
    if not cap.isOpened():
        print(f"No se pudo abrir la camara {CAMARA_INDEX}. Proba con 1 o 2.")
        sys.exit(1)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    esp_ok = False
    resultado_actual = None
    datos_actual = {}
    print("Camara abierta. Corriendo...\n")
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        ahora = time.time()
        if (ahora - ultimo_envio_t) >= COOLDOWN_SEG:
            resultado, datos, dg, da = clasificar(frame)
            if resultado is not None and resultado != ultimo_resultado:
                print(f"  {resultado} | grieta={datos['grieta']} agujero={datos['agujero']}")
                esp_ok = enviar_al_esp32(resultado)
                ultimo_resultado = resultado
                ultimo_envio_t = ahora
            resultado_actual = resultado
            datos_actual = datos
            if dg is not None:
                cv2.imshow("Debug: Grietas", dg)
            if da is not None:
                cv2.imshow("Debug: Agujeros", da)
        frame_display = dibujar_overlay(frame, resultado_actual, datos_actual, esp_ok)
        cv2.imshow("Control de Calidad", frame_display)
        tecla = cv2.waitKey(1) & 0xFF
        if tecla == ord('q'):
            break
        elif tecla == ord('c'):
            calibrar(frame)
            ultimo_resultado = None
        elif tecla == ord('r'):
            referencia_bordes = None
            ultimo_resultado = None
            print("  Calibracion borrada.")
    cap.release()
    cv2.destroyAllWindows()

if __name__ == "__main__":
    main()