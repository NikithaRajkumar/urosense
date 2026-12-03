#include "HX711.h"
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <stdlib.h>

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>

// ---------------- PIN CONFIGURATION ----------------
#define DT 18
#define SCK 19
#define EMPTY_BUTTON 23
#define NEW_PATIENT_BUTTON 25
#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_RESET -1
#define OLED_ADDRESS 0x3C

// ---------------- COMPONENTS ----------------
HX711 scale;
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, OLED_RESET);

// ---------------- CALIBRATION ----------------
float ADC_PER_KG = 420.0;
long residualOffset = 0;

// ---------------- ROLLING BASELINE DRIFT COMPENSATION ----------------
// Baseline is adjusted only when the bag is effectively empty.
// A full window of stable readings is required before updating it.
const int DRIFT_WINDOW_SIZE = 10;
const float DRIFT_EMPTY_WINDOW_ML = 2.0;
const long DRIFT_STABILITY_COUNTS = 8;
long driftSamples[DRIFT_WINDOW_SIZE];
int driftSampleIndex = 0;
int driftSampleCount = 0;
unsigned long lastDriftUpdate = 0;
const unsigned long driftUpdateInterval = 1000;

// ---------------- WIFI CONFIGURATION ----------------
const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";

// ---------------- FIREBASE CONFIGURATION ----------------
const char* FIREBASE_URL =
"https://urosense-a8469-default-rtdb.asia-southeast1.firebasedatabase.app";

// ---------------- FIREBASE TIMING ----------------
unsigned long lastFirebaseUpload = 0;
const unsigned long firebaseInterval = 5000;

// ---------------- PATIENT MANAGEMENT ----------------
struct PatientRecord {
  int patientID;
  float patientWeight;
  float totalUrine;
  int emptyingEvents;
};
PatientRecord history[10];
int historyCount = 0;
int patientNumber = 1;
float patientWeight = 60.0;
char patientName[12];

// ---------------- URINE MEASUREMENTS ----------------
float currentVolume = 0;
float maxBagVolume = 0;
float cumulativeUrine = 0;
float previousReportTotal = 0;
float latestHourlyOutput = 0;
float latestOutputPerKg = 0;

// ---------------- BAG MANAGEMENT ----------------
int bagEmptyCount = 0;
const float EMPTY_THRESHOLD = 50.0;

// ---------------- BUTTON MANAGEMENT ----------------
volatile bool emptyButtonPressed = false;
volatile bool patientButtonPressed = false;
unsigned long lastEmptyPress = 0;
unsigned long lastPatientPress = 0;
const unsigned long debounceDelay = 300;

// ---------------- TIMING ----------------
// 30 seconds represents one simulated hour.
const unsigned long interval = 30000;
unsigned long previousTime = 0;

// ---------------- CLINICAL THRESHOLD ----------------
const float LOW_OUTPUT_THRESHOLD = 0.5;
int lowOutputPeriods = 0;
const int REQUIRED_LOW_PERIODS = 6;


// ====================================================
//                  WIFI CONNECTION
// ====================================================
void connectWiFi() {
  Serial.println();
  Serial.println("Connecting to WiFi...");
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD, 6);

  unsigned long startTime = millis();
  while (WiFi.status() != WL_CONNECTED &&
         millis() - startTime < 20000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("WiFi Connected!");
    Serial.print("IP Address: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("WiFi Connection Failed!");
    Serial.println("Monitoring will continue offline.");
  }
}


// ====================================================
//                 FIREBASE REQUEST
// ====================================================
int firebaseRequest(String path, String payload, bool usePost) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi disconnected. Reconnecting...");
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD, 6);

    unsigned long startTime = millis();
    while (WiFi.status() != WL_CONNECTED &&
           millis() - startTime < 5000) {
      delay(250);
    }
  }

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("Firebase upload skipped: No WiFi.");
    return -1;
  }

  WiFiClientSecure client;
  // Temporary Wokwi testing configuration.
  // Production deployment requires TLS certificate validation.
  client.setInsecure();

  HTTPClient https;
  String url = String(FIREBASE_URL) + path;

  if (!https.begin(client, url)) {
    Serial.println("Firebase connection failed!");
    return -1;
  }
  https.setTimeout(2000);
  https.addHeader("Content-Type", "application/json");

  int httpCode;
  if (usePost) {
    httpCode = https.POST(payload);
  } else {
    httpCode = https.PUT(payload);
  }

  if (httpCode == 200) {
    Serial.println("Firebase Upload Successful!");
  } else {
    Serial.print("Firebase HTTP Error: ");
    Serial.println(httpCode);
    Serial.println(https.getString());
  }

  https.end();
  return httpCode;
}


// ====================================================
//              LIVE DATA UPLOAD
// ====================================================
void uploadLiveData() {
  String path = "/urosense/patients/" + String(patientName) + "/live.json";

  String jsonData = "{";
  jsonData += "\"patientID\":\"";
  jsonData += patientName;
  jsonData += "\",";
  jsonData += "\"patientWeight\":";
  jsonData += String(patientWeight, 2);
  jsonData += ",";
  jsonData += "\"currentVolume\":";
  jsonData += String(currentVolume, 2);
  jsonData += ",";
  jsonData += "\"cumulativeUrine\":";
  jsonData += String(cumulativeUrine, 2);
  jsonData += ",";
  jsonData += "\"totalUrine\":";
  jsonData += String(cumulativeUrine + currentVolume, 2);
  jsonData += ",";
  jsonData += "\"hourlyOutput\":";
  jsonData += String(latestHourlyOutput, 2);
  jsonData += ",";
  jsonData += "\"outputPerKg\":";
  jsonData += String(latestOutputPerKg, 2);
  jsonData += ",";
  jsonData += "\"lowOutputPeriods\":";
  jsonData += String(lowOutputPeriods);
  jsonData += ",";
  jsonData += "\"bagEmptyCount\":";
  jsonData += String(bagEmptyCount);
  jsonData += "}";

  Serial.println();
  Serial.println("Uploading Live Patient Data...");
  firebaseRequest(path, jsonData, false);
}


// ====================================================
//              HOURLY REPORT UPLOAD
// ====================================================
void uploadHourlyReport() {
  String path = "/urosense/hourlyReports/" + String(patientName) + ".json";

  String jsonData = "{";
  jsonData += "\"patientID\":\"";
  jsonData += patientName;
  jsonData += "\",";
  jsonData += "\"patientWeight\":";
  jsonData += String(patientWeight, 2);
  jsonData += ",";
  jsonData += "\"urineProduced\":";
  jsonData += String(latestHourlyOutput, 2);
  jsonData += ",";
  jsonData += "\"outputPerKg\":";
  jsonData += String(latestOutputPerKg, 2);
  jsonData += ",";
  jsonData += "\"lowOutputPeriods\":";
  jsonData += String(lowOutputPeriods);
  jsonData += ",";
  jsonData += "\"alert\":";
  jsonData += (lowOutputPeriods >= REQUIRED_LOW_PERIODS) ? "true" : "false";
  jsonData += "}";

  firebaseRequest(path, jsonData, true);
}


// ====================================================
//               BAG EVENT UPLOAD
// ====================================================
void uploadBagEvent() {
  String path = "/urosense/bagEvents/" + String(patientName) + ".json";

  String jsonData = "{";
  jsonData += "\"patientID\":\"";
  jsonData += patientName;
  jsonData += "\",";
  jsonData += "\"event\":\"BAG_EMPTIED\",";
  jsonData += "\"bagEmptyCount\":";
  jsonData += String(bagEmptyCount);
  jsonData += ",";
  jsonData += "\"collectedVolume\":";
  jsonData += String(cumulativeUrine, 2);
  jsonData += "}";

  firebaseRequest(path, jsonData, true);
}


// ====================================================
//             PATIENT SUMMARY UPLOAD
// ====================================================
void uploadPatientSummary(String id, float weight, float total, int events) {
  String path = "/urosense/patients/" + id + "/summary.json";

  String jsonData = "{";
  jsonData += "\"patientID\":\"";
  jsonData += id;
  jsonData += "\",";
  jsonData += "\"patientWeight\":";
  jsonData += String(weight, 2);
  jsonData += ",";
  jsonData += "\"totalUrine\":";
  jsonData += String(total, 2);
  jsonData += ",";
  jsonData += "\"emptyingEvents\":";
  jsonData += String(events);
  jsonData += "}";

  firebaseRequest(path, jsonData, false);
}


// ====================================================
//                 PATIENT ID
// ====================================================
void generatePatientID() {
  sprintf(patientName, "P%03d", patientNumber);
}


// ====================================================
//              PATIENT WEIGHT INPUT
// ====================================================
float getPatientWeight(const char* idToPrompt) {
  while (true) {
    Serial.println();
    Serial.println("==============================");
    Serial.print("Enter Weight for ");
    Serial.print(idToPrompt);
    Serial.println(" (kg):");
    Serial.println("==============================");

    while (Serial.available() == 0) {
      delay(10);
    }

    String input = Serial.readStringUntil('\n');
    input.trim();

    char *endPointer;
    float enteredWeight = strtof(input.c_str(), &endPointer);

    if (endPointer == input.c_str() ||
        *endPointer != '\0' ||
        enteredWeight <= 0 ||
        enteredWeight > 300 ||
        enteredWeight != enteredWeight) {
      Serial.println("INVALID WEIGHT!");
      Serial.println("Enter a valid weight between 1 and 300 kg.");
      continue;
    }

    Serial.println("------------------------------");
    Serial.print("Weight Registered: ");
    Serial.print(enteredWeight, 2);
    Serial.println(" kg");
    Serial.println("Patient Weight Saved!");
    return enteredWeight;
  }
}


// ====================================================
//                    OLED DISPLAY
// ====================================================
void updateOLED() {
  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);

  display.setCursor(25, 0);
  display.println("UROSENSE");
  display.drawLine(0, 11, 127, 11, SSD1306_WHITE);

  display.setCursor(0, 15);
  display.print("Patient: ");
  display.println(patientName);

  display.setCursor(0, 26);
  display.print("Bag: ");
  display.print(currentVolume, 0);
  display.println(" mL");

  display.setCursor(0, 37);
  display.print("Total: ");
  display.print(cumulativeUrine + currentVolume, 0);
  display.println(" mL");

  display.setCursor(0, 48);
  display.print("Weight: ");
  display.print(patientWeight, 0);
  display.print(" kg");

  display.setCursor(0, 57);
  display.print("Low: ");
  display.print(lowOutputPeriods);
  display.println("/6");

  display.display();
}


// ====================================================
//          ROLLING BASELINE DRIFT COMPENSATION
// ====================================================
void resetDriftWindow() {
  driftSampleIndex = 0;
  driftSampleCount = 0;
  lastDriftUpdate = millis();
}

// Add a raw HX711 reading to the rolling window.
// Only call while the bag is effectively empty and the
// measured volume and recorded maximum are both near zero.
void updateRollingBaseline(long rawReading) {

  if (millis() - lastDriftUpdate < driftUpdateInterval) {
    return;
  }

  lastDriftUpdate = millis();

  driftSamples[driftSampleIndex] = rawReading;

  driftSampleIndex =
    (driftSampleIndex + 1) % DRIFT_WINDOW_SIZE;

  if (driftSampleCount < DRIFT_WINDOW_SIZE) {
    driftSampleCount++;
  }

  if (driftSampleCount < DRIFT_WINDOW_SIZE) {

    Serial.print("Drift Samples: ");
    Serial.print(driftSampleCount);
    Serial.print("/");
    Serial.println(DRIFT_WINDOW_SIZE);

    return;
  }

  long sum = 0;
  long minValue = driftSamples[0];
  long maxValue = driftSamples[0];

  for (int i = 0; i < DRIFT_WINDOW_SIZE; i++) {

    sum += driftSamples[i];

    if (driftSamples[i] < minValue)
      minValue = driftSamples[i];

    if (driftSamples[i] > maxValue)
      maxValue = driftSamples[i];
  }

  long rollingAverage = sum / DRIFT_WINDOW_SIZE;

  long spread = maxValue - minValue;

  long difference = rollingAverage - residualOffset;

  Serial.println("----- ROLLING BASELINE DIAGNOSTICS -----");

  Serial.print("Drift Samples: ");
  Serial.print(driftSampleCount);
  Serial.println("/10");

  Serial.print("Minimum ADC: ");
  Serial.println(minValue);

  Serial.print("Maximum ADC: ");
  Serial.println(maxValue);

  Serial.print("Reading Spread: ");
  Serial.println(spread);

  Serial.print("Rolling Average ADC: ");
  Serial.println(rollingAverage);

  Serial.print("Previous Baseline ADC: ");
  Serial.println(residualOffset);

  Serial.print("Baseline Difference: ");
  Serial.println(difference);

  if (spread > DRIFT_STABILITY_COUNTS) {

    Serial.println("Drift Status: UNSTABLE");
    Serial.println("Baseline update skipped.");

    return;
  }

  Serial.println("Drift Status: STABLE");

  if (labs(difference) <= 1) {

    Serial.println("Baseline already aligned.");
    Serial.println("No adjustment needed.");

    return;
  }

  residualOffset = rollingAverage;

  Serial.print("Rolling baseline adjusted. New ADC baseline: ");
  Serial.println(residualOffset);
}

// ====================================================
//          AUTOMATIC ZERO-POINT RE-ANCHORING
// ====================================================
bool reanchorEmptyBaseline() {
  if (!scale.is_ready()) {
    Serial.println("Re-anchoring skipped: HX711 not ready.");
    return false;
  }

  long newBaseline = scale.get_value(10);
  residualOffset = newBaseline;
  currentVolume = 0;
  resetDriftWindow();

  Serial.print("New empty-bag baseline (ADC): ");
  Serial.println(residualOffset);
  Serial.println("Zero-point re-anchoring completed.");
  return true;
}


// ====================================================
//                  EMPTY BAG FUNCTION
// ====================================================
void emptyBag() {
  Serial.println();
  Serial.println("==============================");
  Serial.println("NURSE EMPTY BAG BUTTON PRESSED");
  Serial.println("==============================");

  if (currentVolume <= EMPTY_THRESHOLD &&
      maxBagVolume > EMPTY_THRESHOLD) {

    float collectedVolume = maxBagVolume;

    if (!reanchorEmptyBaseline()) {
      Serial.println("BAG RESET NOT COMPLETED: baseline update failed.");
      updateOLED();
      return;
    }

    cumulativeUrine += collectedVolume;
    maxBagVolume = 0;
    bagEmptyCount++;
    previousReportTotal = cumulativeUrine;
    previousTime = millis();

    Serial.println("BAG RESET SUCCESSFUL!");
    Serial.print("Transferred Volume: ");
    Serial.print(collectedVolume, 2);
    Serial.println(" mL");

    Serial.print("New Cumulative Urine: ");
    Serial.print(cumulativeUrine);
    Serial.println(" mL");

    Serial.print("Emptying Events: ");
    Serial.println(bagEmptyCount);
    Serial.println("New Collection Cycle Started!");

    uploadBagEvent();
    uploadLiveData();

  } else {
    Serial.println("BAG RESET NOT COMPLETED!");
    Serial.println("Ensure the bag is emptied before pressing.");
  }

  updateOLED();
}


// ====================================================
//                 NEW PATIENT FUNCTION
// ====================================================
void newPatient() {
  Serial.println();
  Serial.println("==============================");
  Serial.println("NEW PATIENT BUTTON PRESSED");
  Serial.println("==============================");

  if (currentVolume > EMPTY_THRESHOLD ||
      maxBagVolume > EMPTY_THRESHOLD) {
    Serial.println("PATIENT CHANGE BLOCKED!");
    Serial.println("Empty the previous patient's bag first.");
    return;
  }

  if (historyCount >= 10) {
    Serial.println("PATIENT HISTORY FULL!");
    Serial.println("Archive capacity reached.");
    return;
  }

  int nextPatientNumber = patientNumber + 1;
  char nextPatientName[12];

  sprintf(nextPatientName, "P%03d", nextPatientNumber);

  Serial.println();
  Serial.println("NEW PATIENT REGISTRATION");
  Serial.print("Next Patient ID: ");
  Serial.println(nextPatientName);

  float newWeight = getPatientWeight(nextPatientName);

  history[historyCount].patientID = patientNumber;
  history[historyCount].patientWeight = patientWeight;
  history[historyCount].totalUrine = cumulativeUrine + currentVolume;
  history[historyCount].emptyingEvents = bagEmptyCount;
  historyCount++;

  uploadPatientSummary(
    String(patientName),
    patientWeight,
    cumulativeUrine + currentVolume,
    bagEmptyCount
  );

  Serial.println();
  Serial.println("PREVIOUS PATIENT SESSION SAVED!");
  Serial.print("Archived Patient: ");
  Serial.println(patientName);
  Serial.print("Total Urine: ");
  Serial.print(cumulativeUrine + currentVolume);
  Serial.println(" mL");

  patientNumber++;
  generatePatientID();

  patientWeight = newWeight;
  currentVolume = 0;
  maxBagVolume = 0;
  cumulativeUrine = 0;
  previousReportTotal = 0;
  latestHourlyOutput = 0;
  latestOutputPerKg = 0;
  bagEmptyCount = 0;
  lowOutputPeriods = 0;
  previousTime = millis();
  resetDriftWindow();

  Serial.println("------------------------------");
  Serial.print("NEW PATIENT CREATED: ");
  Serial.println(patientName);
  Serial.print("Patient Weight: ");
  Serial.print(patientWeight);
  Serial.println(" kg");
  Serial.println("Previous Data Archived!");
  Serial.println("New Monitoring Session Started!");

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(20, 5);
  display.println("UROSENSE");
  display.setCursor(10, 22);
  display.println("NEW PATIENT");
  display.setCursor(10, 38);
  display.print("Patient: ");
  display.println(patientName);
  display.setCursor(10, 50);
  display.print("Weight: ");
  display.print(patientWeight);
  display.println(" kg");
  display.display();

  delay(1500);
  updateOLED();
}


// ====================================================
//                 BUTTON HANDLING
// ====================================================
void checkButtons() {
  unsigned long now = millis();

  bool emptyPressed = false;
  bool patientPressed = false;

  noInterrupts();
  emptyPressed = emptyButtonPressed;
  patientPressed = patientButtonPressed;
  emptyButtonPressed = false;
  patientButtonPressed = false;
  interrupts();

  if (emptyPressed && now - lastEmptyPress >= debounceDelay) {
    lastEmptyPress = now;
    emptyBag();
  }

  if (patientPressed && now - lastPatientPress >= debounceDelay) {
    lastPatientPress = now;
    newPatient();
  }
}

// ---------------- BUTTON INTERRUPTS ----------------
void IRAM_ATTR emptyButtonISR() {
  emptyButtonPressed = true;
}

void IRAM_ATTR patientButtonISR() {
  patientButtonPressed = true;
}


// ====================================================
//                       SETUP
// ====================================================
void setup() {
  Serial.begin(115200);
  Serial.setTimeout(30000);

  pinMode(EMPTY_BUTTON, INPUT_PULLUP);
  pinMode(NEW_PATIENT_BUTTON, INPUT_PULLUP);

  attachInterrupt(
    digitalPinToInterrupt(EMPTY_BUTTON),
    emptyButtonISR,
    FALLING
  );

  attachInterrupt(
    digitalPinToInterrupt(NEW_PATIENT_BUTTON),
    patientButtonISR,
    FALLING
  );

  Wire.begin(21, 22);
  scale.begin(DT, SCK);
  generatePatientID();

  Serial.println("==============================");
  Serial.println("       UROSENSE SYSTEM");
  Serial.println(" MULTI-PATIENT MONITORING");
  Serial.println("==============================");

  if (!display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDRESS)) {
    Serial.println("OLED Initialization Failed!");
    while (1);
  }

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(20, 20);
  display.println("UROSENSE");
  display.setCursor(10, 35);
  display.println("Initializing...");
  display.display();

  delay(2000);

  if (scale.is_ready()) {
    Serial.println("HX711 Connected!");
    scale.tare(20);
    delay(1000);
    residualOffset = scale.get_value(20);
    Serial.println("Empty Bag Tare Completed!");
  } else {
    Serial.println("HX711 Connection Failed!");
    while (1);
  }

  resetDriftWindow();

  patientWeight = getPatientWeight(patientName);
  previousTime = millis();

  Serial.println();
  Serial.print("Active Patient: ");
  Serial.println(patientName);
  Serial.println("UROSENSE READY!");

  connectWiFi();
  updateOLED();
}


// ====================================================
//                       MAIN LOOP
// ====================================================
void loop() {
  if (!scale.is_ready()) {
    return;
  }

  long netRaw = scale.get_value(10);
  netRaw -= residualOffset;

  float weightGrams = (netRaw / ADC_PER_KG) * 1000.0;
  if (weightGrams < 0) {
    weightGrams = 0;
  }

  currentVolume = weightGrams;

  if (currentVolume > maxBagVolume) {
    maxBagVolume = currentVolume;
  }

  // Rolling compensation is enabled only when both the
  // present reading and recorded bag maximum are near zero.
  // It is deliberately disabled during normal urine collection.
  if (currentVolume <= DRIFT_EMPTY_WINDOW_ML &&
      maxBagVolume <= DRIFT_EMPTY_WINDOW_ML) {
    updateRollingBaseline(scale.get_value(10));
  } else {
    resetDriftWindow();
  }

  // Process button presses after refreshing sensor values.
  checkButtons();

  Serial.println("------------------------------");
  Serial.print("Patient: ");
  Serial.println(patientName);
  Serial.print("Current Bag Volume: ");
  Serial.print(currentVolume, 2);
  Serial.println(" mL");
  Serial.print("Previous Collected Volume: ");
  Serial.print(cumulativeUrine, 2);
  Serial.println(" mL");
  Serial.print("Total Urine Output: ");
  Serial.print(cumulativeUrine + currentVolume, 2);
  Serial.println(" mL");

  updateOLED();

  // ---------------- HOURLY REPORT ----------------
  unsigned long currentTime = millis();

  if (currentTime - previousTime >= interval) {
    float totalUrine = cumulativeUrine + currentVolume;
    float urineProduced = totalUrine - previousReportTotal;

    if (urineProduced < 0) {
      urineProduced = 0;
    }

    latestHourlyOutput = urineProduced;
    latestOutputPerKg = latestHourlyOutput / patientWeight;

    Serial.println("==============================");
    Serial.print("PATIENT REPORT: ");
    Serial.println(patientName);
    Serial.print("Urine Produced: ");
    Serial.print(latestHourlyOutput, 2);
    Serial.println(" mL");
    Serial.print("Hourly Output: ");
    Serial.print(latestHourlyOutput, 2);
    Serial.println(" mL/hr");
    Serial.print("Urine Output Rate: ");
    Serial.print(latestOutputPerKg, 2);
    Serial.println(" mL/kg/hr");

    if (latestOutputPerKg < LOW_OUTPUT_THRESHOLD) {
      lowOutputPeriods++;
      Serial.println("WARNING: LOW URINE OUTPUT!");
      Serial.print("Consecutive Low Periods: ");
      Serial.print(lowOutputPeriods);
      Serial.println(" / 6");
    } else {
      lowOutputPeriods = 0;
      Serial.println("Urine Output: NORMAL");
    }

    if (lowOutputPeriods >= REQUIRED_LOW_PERIODS) {
      Serial.println("==============================");
      Serial.println("CLINICAL SUPPORT ALERT");
      Serial.println("AKI RISK ASSESSMENT REQUIRED");
    }

    previousReportTotal = totalUrine;
    previousTime = currentTime;

    uploadHourlyReport();
    updateOLED();
  }

  // ---------------- FIREBASE LIVE UPLOAD ----------------
  if (millis() - lastFirebaseUpload >= firebaseInterval) {
    uploadLiveData();
    lastFirebaseUpload = millis();
  }

  delay(1000);
}
