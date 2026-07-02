/*
  ============================================================
    ESP32 — Servidor Wi-Fi para Cinta Clasificadora
    Con página web de control integrada

    Abrí en el navegador: http://IP-DEL-ESP32/
    Rutas:
      GET /          → página web de control
      GET /intacta   → servo zona A + para cinta
      GET /defectuosa→ servo zona B + para cinta
      GET /status    → JSON con estado actual
  ============================================================
  LIBRERÍA NECESARIA (Arduino IDE → Library Manager):
    - ESP32Servo  (por Kevin Harrington)

  CONEXIONES:
    L298N IN1   → GPIO 26
    L298N IN2   → GPIO 27
    ENA y ENB   → jumper puesto (sin cable al ESP32)
    Servo señal → GPIO 13
    Servo VCC   → 5V ESP32
    Servo GND   → GND ESP32
    LED verde   → GPIO 2
    LED rojo    → GPIO 4

  PASOS:
    1. Cambiá WIFI_SSID y WIFI_PASS
    2. Cargá al ESP32
    3. Abrí Serial Monitor a 115200
    4. Copiá la IP → abrila en el navegador
  ============================================================
*/

#include <WiFi.h>
#include <WebServer.h>
#include <ESP32Servo.h>

// ─────────────────────────────────────────
//  CONFIGURACIÓN — EDITÁ ESTOS VALORES
// ─────────────────────────────────────────

const char* WIFI_SSID = "Melbuezo";
const char* WIFI_PASS = "20102029";

const int PIN_IN1          = 26;
const int PIN_IN2          = 27;
const int PIN_SERVO        = 13;
const int PIN_LED_OK       = 2;
const int PIN_LED_MAL      = 4;

const int SERVO_REPOSO     = 90;
const int SERVO_INTACTA    = 45;
const int SERVO_DEFECTUOSA = 135;
const int TIEMPO_DESVIO_MS = 2500;

// ─────────────────────────────────────────
//  VARIABLES GLOBALES
// ─────────────────────────────────────────

WebServer servidor(80);
Servo servoDesvio;
String ultimoResultado = "Esperando";
bool cintaActiva = true;
int contIntactas = 0;
int contDefectuosas = 0;

// ─────────────────────────────────────────
//  MOTOR
// ─────────────────────────────────────────

void cintaEncendida() {
  digitalWrite(PIN_IN1, HIGH);
  digitalWrite(PIN_IN2, LOW);
  cintaActiva = true;
}

void cintaApagada() {
  digitalWrite(PIN_IN1, LOW);
  digitalWrite(PIN_IN2, LOW);
  cintaActiva = false;
}

// ─────────────────────────────────────────
//  CLASIFICACIÓN
// ─────────────────────────────────────────

void clasificarIntacta() {
  Serial.println(">> INTACTA");
  cintaApagada();
  delay(400);
  servoDesvio.write(SERVO_INTACTA);
  digitalWrite(PIN_LED_OK,  HIGH);
  digitalWrite(PIN_LED_MAL, LOW);
  delay(TIEMPO_DESVIO_MS);
  servoDesvio.write(SERVO_REPOSO);
  delay(300);
  cintaEncendida();
  ultimoResultado = "INTACTA";
  contIntactas++;
  Serial.println("   Cinta reanudada.\n");
}

void clasificarDefectuosa() {
  Serial.println(">> DEFECTUOSA");
  cintaApagada();
  delay(400);
  servoDesvio.write(SERVO_DEFECTUOSA);
  digitalWrite(PIN_LED_OK,  LOW);
  digitalWrite(PIN_LED_MAL, HIGH);
  delay(TIEMPO_DESVIO_MS);
  servoDesvio.write(SERVO_REPOSO);
  delay(300);
  cintaEncendida();
  ultimoResultado = "DEFECTUOSA";
  contDefectuosas++;
  Serial.println("   Cinta reanudada.\n");
}

// ─────────────────────────────────────────
//  PÁGINA WEB
// ─────────────────────────────────────────

String paginaHTML() {
  String colorResultado = "#555";
  String iconoResultado = "⏳";
  if (ultimoResultado == "INTACTA")    { colorResultado = "#22c55e"; iconoResultado = "✅"; }
  if (ultimoResultado == "DEFECTUOSA") { colorResultado = "#ef4444"; iconoResultado = "❌"; }

  String html = R"rawhtml(
<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Cinta Clasificadora</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; min-height: 100vh; padding: 20px; }
    h1 { text-align: center; font-size: 20px; font-weight: 600; margin-bottom: 6px; color: #f8fafc; }
    .sub { text-align: center; font-size: 13px; color: #64748b; margin-bottom: 24px; }
    .card { background: #1e293b; border-radius: 16px; padding: 20px; margin-bottom: 16px; border: 1px solid #334155; }
    .label { font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #64748b; margin-bottom: 8px; }
    .resultado { font-size: 28px; font-weight: 700; color: )rawhtml";
  html += colorResultado;
  html += R"rawhtml(; display: flex; align-items: center; gap: 10px; }
    .stats { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .stat { background: #0f172a; border-radius: 12px; padding: 16px; text-align: center; }
    .stat-num { font-size: 32px; font-weight: 700; }
    .stat-ok  { color: #22c55e; }
    .stat-mal { color: #ef4444; }
    .stat-label { font-size: 12px; color: #64748b; margin-top: 4px; }
    .btns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 16px; }
    .btn { padding: 16px; border: none; border-radius: 12px; font-size: 15px; font-weight: 600; cursor: pointer; width: 100%; }
    .btn-ok  { background: #16a34a; color: white; }
    .btn-mal { background: #dc2626; color: white; }
    .btn-ok:active  { background: #15803d; }
    .btn-mal:active { background: #b91c1c; }
    .btn-reset { background: #1e293b; color: #94a3b8; border: 1px solid #334155; padding: 12px; border-radius: 12px; font-size: 13px; cursor: pointer; width: 100%; margin-bottom: 16px; }
    .cinta-estado { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #94a3b8; }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: )rawhtml";
  html += (cintaActiva ? "#22c55e" : "#ef4444");
  html += R"rawhtml(; }
    .footer { text-align: center; font-size: 11px; color: #334155; margin-top: 8px; }
  </style>
</head>
<body>
  <h1>🏭 Cinta Clasificadora</h1>
  <p class="sub">Control de Calidad Estructural</p>

  <div class="card">
    <div class="label">Último resultado</div>
    <div class="resultado">)rawhtml";
  html += iconoResultado + " " + ultimoResultado;
  html += R"rawhtml(</div>
  </div>

  <div class="card">
    <div class="label">Contador de piezas</div>
    <div class="stats">
      <div class="stat">
        <div class="stat-num stat-ok">)rawhtml";
  html += String(contIntactas);
  html += R"rawhtml(</div>
        <div class="stat-label">✅ Intactas</div>
      </div>
      <div class="stat">
        <div class="stat-num stat-mal">)rawhtml";
  html += String(contDefectuosas);
  html += R"rawhtml(</div>
        <div class="stat-label">❌ Defectuosas</div>
      </div>
    </div>
  </div>

  <div class="card">
    <div class="label">Control manual</div>
    <p style="font-size:12px;color:#64748b;margin-bottom:14px;">Usá estos botones para probar el servo sin necesitar la cámara</p>
    <div class="btns">
      <button class="btn btn-ok"  onclick="enviar('/intacta')">✅ Intacta</button>
      <button class="btn btn-mal" onclick="enviar('/defectuosa')">❌ Defectuosa</button>
    </div>
    <button class="btn-reset" onclick="resetContador()">🔄 Resetear contador</button>
    <div class="cinta-estado">
      <div class="dot"></div>
      Cinta: )rawhtml";
  html += (cintaActiva ? "girando" : "detenida");
  html += R"rawhtml(
    </div>
  </div>

  <div class="footer">Actualizá la página para ver el estado nuevo</div>

  <script>
    function enviar(ruta) {
      fetch(ruta)
        .then(r => r.text())
        .then(() => setTimeout(() => location.reload(), 3000));
    }
    function resetContador() {
      fetch('/reset').then(() => location.reload());
    }
  </script>
</body>
</html>
)rawhtml";
  return html;
}

// ─────────────────────────────────────────
//  RUTAS DEL SERVIDOR
// ─────────────────────────────────────────

void handleRoot() {
  servidor.send(200, "text/html", paginaHTML());
}

void handleIntacta() {
  servidor.send(200, "text/plain", "OK:INTACTA");
  clasificarIntacta();
}

void handleDefectuosa() {
  servidor.send(200, "text/plain", "OK:DEFECTUOSA");
  clasificarDefectuosa();
}

void handleStatus() {
  String json = "{\"estado\":\"" + ultimoResultado + "\","
                "\"cinta\":" + (cintaActiva ? "true" : "false") + ","
                "\"intactas\":" + String(contIntactas) + ","
                "\"defectuosas\":" + String(contDefectuosas) + ","
                "\"ip\":\"" + WiFi.localIP().toString() + "\","
                "\"uptime_ms\":" + String(millis()) + "}";
  servidor.send(200, "application/json", json);
}

void handleReset() {
  contIntactas = 0;
  contDefectuosas = 0;
  ultimoResultado = "Esperando";
  servidor.send(200, "text/plain", "OK:RESET");
  Serial.println(">> Contador reseteado.");
}

void handleNotFound() {
  servidor.send(404, "text/plain", "Ruta no encontrada.");
}

// ─────────────────────────────────────────
//  SETUP
// ─────────────────────────────────────────

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=====================================");
  Serial.println("  Cinta Clasificadora — ESP32");
  Serial.println("=====================================");

  pinMode(PIN_IN1,     OUTPUT);
  pinMode(PIN_IN2,     OUTPUT);
  pinMode(PIN_LED_OK,  OUTPUT);
  pinMode(PIN_LED_MAL, OUTPUT);

  // Test LEDs
  digitalWrite(PIN_LED_OK,  HIGH); delay(300);
  digitalWrite(PIN_LED_MAL, HIGH); delay(300);
  digitalWrite(PIN_LED_OK,  LOW);
  digitalWrite(PIN_LED_MAL, LOW);

  // Servo
  servoDesvio.attach(PIN_SERVO);
  servoDesvio.write(SERVO_REPOSO);
  Serial.println("Servo en posicion reposo.");

  // Wi-Fi
  Serial.printf("\nConectando a Wi-Fi: %s\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  int intentos = 0;
  while (WiFi.status() != WL_CONNECTED && intentos < 20) {
    delay(500); Serial.print("."); intentos++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("\nWi-Fi conectado.");
    Serial.print("Abre esta direccion en tu navegador: http://");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("\nNo se pudo conectar al Wi-Fi.");
    for (int i = 0; i < 10; i++) {
      digitalWrite(PIN_LED_MAL, HIGH); delay(200);
      digitalWrite(PIN_LED_MAL, LOW);  delay(200);
    }
  }

  // Rutas
  servidor.on("/",           HTTP_GET, handleRoot);
  servidor.on("/intacta",    HTTP_GET, handleIntacta);
  servidor.on("/defectuosa", HTTP_GET, handleDefectuosa);
  servidor.on("/status",     HTTP_GET, handleStatus);
  servidor.on("/reset",      HTTP_GET, handleReset);
  servidor.onNotFound(handleNotFound);
  servidor.begin();
  Serial.println("Servidor HTTP listo en puerto 80.");

  // Arrancar cinta
  cintaEncendida();
  Serial.println("Cinta encendida. Sistema listo.\n");
}

// ─────────────────────────────────────────
//  LOOP
// ─────────────────────────────────────────

void loop() {
  servidor.handleClient();
  delay(2);
}
