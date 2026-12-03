import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.5/firebase-app.js";
import { getDatabase, onValue, ref } from "https://www.gstatic.com/firebasejs/10.12.5/firebase-database.js";

const firebaseConfig = {
  apiKey: "AIzaSyDbeG0B0vBb4F4-3XsWjJ88BS5XyhjX8nw",
  authDomain: "urosense-a8469.firebaseapp.com",
  databaseURL: "https://urosense-a8469-default-rtdb.asia-southeast1.firebasedatabase.app",
  projectId: "urosense-a8469",
  storageBucket: "urosense-a8469.firebasestorage.app",
  messagingSenderId: "783335025019",
  appId: "1:783335025019:web:f84b18c9987a609a1c35de"
};

const LOW_OUTPUT_PERIOD_THRESHOLD = 6;
const app = initializeApp(firebaseConfig);
const database = getDatabase(app);
const elements = Object.fromEntries([
  "connection-indicator", "connection-label", "last-updated", "system-message",
  "patient-select", "patient-title", "patient-weight", "bag-empty-count", "monitoring-state",
  "current-volume", "cumulative-urine", "total-urine", "hourly-output", "output-per-kg",
  "low-output-periods", "clinical-alert", "alert-heading", "alert-description", "alert-details",
  "alert-patient", "alert-output", "alert-periods", "nav-alert-count", "hourly-chart",
  "adjusted-chart", "hourly-chart-empty", "adjusted-chart-empty", "hourly-chart-wrap",
  "adjusted-chart-wrap", "bag-event-total", "bag-events-body", "patient-record-total",
  "patient-history-body"
].map((id) => [id, document.getElementById(id)]));

let patientRecords = {};
let activePatientId = "";
let livePatient = null;
let summaries = {};
let bagEvents = {};
let hourlyReports = {};
let detachPatientListeners = [];
let hourlyChart = null;
let adjustedChart = null;

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function readNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function formatNumber(value, digits = 2) {
  const number = readNumber(value);
  if (number === null) return "N/A";
  return number.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function formatMetric(value, digits = 2) {
  const number = readNumber(value);
  return number === null ? "—" : number.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function updateLastReceived() {
  elements["last-updated"].textContent = `Last received ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}

function showSystemMessage(message) {
  elements["system-message"].textContent = message;
  elements["system-message"].hidden = false;
}

function clearSystemMessage() {
  elements["system-message"].textContent = "";
  elements["system-message"].hidden = true;
}

function setConnectionStatus(status, label) {
  elements["connection-indicator"].className = `connection-indicator ${status}`;
  elements["connection-label"].textContent = label;
}

function renderPatientOptions() {
  const patientIds = Object.keys(patientRecords).sort();
  const selected = patientIds.includes(activePatientId) ? activePatientId : "";
  elements["patient-select"].replaceChildren();

  if (patientIds.length === 0) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "No patients found";
    elements["patient-select"].append(option);
    elements["patient-select"].disabled = true;
    return;
  }

  for (const patientId of patientIds) {
    const option = document.createElement("option");
    option.value = patientId;
    option.textContent = patientId;
    elements["patient-select"].append(option);
  }
  elements["patient-select"].disabled = false;
  elements["patient-select"].value = selected || patientIds[0];
  if (!selected) selectPatient(patientIds[0]);
}

function detachActivePatientListeners() {
  for (const detach of detachPatientListeners) detach();
  detachPatientListeners = [];
}

function listenToPatientPath(patientId, path, onData, onError) {
  const databaseRef = ref(database, `urosense/${path}/${patientId}`);
  const unsubscribe = onValue(databaseRef, (snapshot) => {
    if (activePatientId !== patientId) return;
    onData(snapshot.val());
    updateLastReceived();
    clearSystemMessage();
  }, (error) => {
    if (activePatientId !== patientId) return;
    console.error(`Firebase read failed for ${path}/${patientId}:`, error);
    onError(error);
    showSystemMessage(`Unable to load ${path} for ${patientId}. Check the Firebase database rules and connection.`);
  });
  detachPatientListeners.push(unsubscribe);
}

function selectPatient(patientId) {
  if (!patientId || !patientRecords[patientId]) return;
  detachActivePatientListeners();
  activePatientId = patientId;
  livePatient = null;
  summaries = {};
  bagEvents = {};
  hourlyReports = {};
  elements["patient-select"].value = patientId;
  elements["patient-title"].textContent = patientId;
  elements["patient-weight"].textContent = "—";
  elements["bag-empty-count"].textContent = "—";
  elements["monitoring-state"].classList.remove("available");
  elements["monitoring-state"].querySelector("span").textContent = "Loading patient data";
  renderLiveMetrics(null);
  renderClinicalAlert(null);
  renderBagEvents({});
  renderCharts({});

  listenToPatientPath(patientId, "patients", (value) => {
    const patient = isRecord(value) ? value : {};
    livePatient = isRecord(patient.live) ? patient.live : null;
    summaries = isRecord(patient.summary) ? patient.summary : {};
    renderLiveMetrics(livePatient);
    renderClinicalAlert(livePatient);
    renderPatientHistory();
  }, () => {
    livePatient = null;
    renderLiveMetrics(null);
    renderClinicalAlert(null);
  });

  listenToPatientPath(patientId, "hourlyReports", (value) => {
    hourlyReports = isRecord(value) ? value : {};
    renderCharts(hourlyReports);
  }, () => {
    hourlyReports = {};
    renderCharts({});
  });

  listenToPatientPath(patientId, "bagEvents", (value) => {
    bagEvents = isRecord(value) ? value : {};
    renderBagEvents(bagEvents);
    renderPatientHistory();
    renderLiveMetrics(livePatient);
  }, () => {
    bagEvents = {};
    renderBagEvents({});
    renderPatientHistory();
  });
  renderPatientHistory();
}

function renderLiveMetrics(patient) {
  const data = isRecord(patient) ? patient : {};
  const weight = readNumber(data.patientWeight);
  elements["patient-weight"].textContent = weight === null ? "N/A" : `${formatNumber(weight)} kg`;
  elements["bag-empty-count"].textContent = formatMetric(data.bagEmptyCount, 0);
  elements["current-volume"].textContent = formatMetric(data.currentVolume);
  elements["cumulative-urine"].textContent = formatMetric(data.cumulativeUrine);
  elements["total-urine"].textContent = formatMetric(data.totalUrine);
  elements["hourly-output"].textContent = formatMetric(data.hourlyOutput);
  elements["output-per-kg"].textContent = formatMetric(data.outputPerKg, 4);
  elements["low-output-periods"].textContent = formatMetric(data.lowOutputPeriods, 0);
  const hasLiveData = isRecord(patient);
  elements["monitoring-state"].classList.toggle("available", hasLiveData);
  elements["monitoring-state"].querySelector("span").textContent = hasLiveData ? "Monitoring data available" : "No live record";
}

function renderClinicalAlert(patient) {
  const data = isRecord(patient) ? patient : {};
  const periods = readNumber(data.lowOutputPeriods);
  const output = readNumber(data.outputPerKg);
  const isWarning = periods !== null && periods >= LOW_OUTPUT_PERIOD_THRESHOLD;
  elements["clinical-alert"].classList.toggle("warning", isWarning);
  elements["clinical-alert"].classList.toggle("normal", !isWarning);
  elements["alert-details"].hidden = !isWarning;
  elements["nav-alert-count"].hidden = !isWarning;
  elements["nav-alert-count"].textContent = isWarning ? "1" : "0";

  if (isWarning) {
    elements["alert-heading"].textContent = "Low urine output requires review";
    elements["alert-description"].textContent = `The device reports ${formatNumber(periods, 0)} consecutive low-output periods (threshold: ${LOW_OUTPUT_PERIOD_THRESHOLD}). Review the patient's measurements and clinical context.`;
    elements["alert-patient"].textContent = activePatientId;
    elements["alert-output"].textContent = output === null ? "N/A" : `${formatNumber(output, 4)} mL/kg/hr`;
    elements["alert-periods"].textContent = formatNumber(periods, 0);
  } else {
    elements["alert-heading"].textContent = patient ? "No alert condition" : "No live alert data";
    elements["alert-description"].textContent = patient
      ? `Current low-output periods: ${periods === null ? "N/A" : formatNumber(periods, 0)}. Alert is raised at ${LOW_OUTPUT_PERIOD_THRESHOLD} or more consecutive low-output periods.`
      : "Select a patient with live data to review the current low-output status.";
  }
}

function validReportEntries(data) {
  return Object.entries(isRecord(data) ? data : {})
    .filter(([, report]) => isRecord(report))
    .sort(([keyA], [keyB]) => keyA.localeCompare(keyB));
}

function renderChart(canvas, emptyElement, wrapElement, chart, values, label, color, backgroundColor, unit) {
  if (chart) chart.destroy();
  if (values.length === 0 || values.every((value) => value === null)) {
    wrapElement.hidden = true;
    emptyElement.hidden = false;
    return null;
  }
  if (typeof Chart === "undefined") {
    wrapElement.hidden = true;
    emptyElement.hidden = false;
    emptyElement.textContent = "Chart.js could not be loaded. Check the browser's internet connection and reload.";
    return null;
  }
  wrapElement.hidden = false;
  emptyElement.hidden = true;
  return new Chart(canvas, {
    type: "line",
    data: {
      labels: values.map((_, index) => `Report ${index + 1}`),
      datasets: [{
        label, data: values, borderColor: color, backgroundColor, borderWidth: 2,
        pointRadius: 3, pointHoverRadius: 5, pointBackgroundColor: color,
        pointBorderColor: "#fff", pointBorderWidth: 1.5, fill: true, tension: 0.28, spanGaps: false
      }]
    },
    options: {
      maintainAspectRatio: false, responsive: true, interaction: { intersect: false, mode: "index" },
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: (context) => `${formatNumber(context.parsed.y)} ${unit}` } }
      },
      scales: {
        x: { grid: { display: false }, border: { display: false }, ticks: { color: "#8998a5", font: { family: "DM Sans", size: 9 }, maxRotation: 0, autoSkip: true } },
        y: { beginAtZero: true, border: { display: false, dash: [3, 3] }, grid: { color: "#eef2f5" }, ticks: { color: "#8998a5", font: { family: "DM Sans", size: 9 }, padding: 8 } }
      }
    }
  });
}

function renderCharts(data) {
  const entries = validReportEntries(data);
  const volumeValues = entries.map(([, report]) => readNumber(report.urineProduced));
  const adjustedValues = entries.map(([, report]) => readNumber(report.outputPerKg));
  hourlyChart = renderChart(
    elements["hourly-chart"], elements["hourly-chart-empty"], elements["hourly-chart-wrap"],
    hourlyChart, volumeValues, "Urine produced", "#168d8a", "rgba(22, 141, 138, .10)", "mL"
  );
  adjustedChart = renderChart(
    elements["adjusted-chart"], elements["adjusted-chart-empty"], elements["adjusted-chart-wrap"],
    adjustedChart, adjustedValues, "Weight-adjusted output", "#4b79a3", "rgba(75, 121, 163, .10)", "mL/kg/hr"
  );
}

function renderBagEvents(data) {
  const entries = Object.values(isRecord(data) ? data : {}).filter(isRecord);
  elements["bag-event-total"].textContent = `${entries.length} ${entries.length === 1 ? "event" : "events"}`;
  elements["bag-events-body"].replaceChildren();
  if (entries.length === 0) {
    appendEmptyRow(elements["bag-events-body"], 4, "No bag-emptying events are available for this patient.");
    return;
  }
  entries.reverse().forEach((event) => {
    const row = document.createElement("tr");
    appendCell(row, event.patientID || activePatientId);
    const eventCell = document.createElement("td");
    const eventTag = document.createElement("span");
    eventTag.className = "event-tag";
    eventTag.textContent = typeof event.event === "string" ? event.event : "N/A";
    eventCell.append(eventTag);
    row.append(eventCell);
    appendCell(row, formatMetric(event.bagEmptyCount, 0));
    appendCell(row, event.collectedVolume === null || event.collectedVolume === undefined ? "N/A" : `${formatNumber(event.collectedVolume)} mL`);
    elements["bag-events-body"].append(row);
  });
}

function appendCell(row, value) {
  const cell = document.createElement("td");
  cell.textContent = String(value);
  row.append(cell);
}

function appendEmptyRow(body, columnCount, message) {
  const row = document.createElement("tr");
  const cell = document.createElement("td");
  cell.className = "table-empty";
  cell.colSpan = columnCount;
  cell.textContent = message;
  row.append(cell);
  body.append(row);
}

function renderPatientHistory() {
  const patientIds = Object.keys(patientRecords).sort();
  elements["patient-record-total"].textContent = `${patientIds.length} ${patientIds.length === 1 ? "record" : "records"}`;
  elements["patient-history-body"].replaceChildren();
  if (patientIds.length === 0) {
    appendEmptyRow(elements["patient-history-body"], 4, "No patient records are available.");
    return;
  }

  for (const patientId of patientIds) {
    const patient = isRecord(patientRecords[patientId]) ? patientRecords[patientId] : {};
    const live = isRecord(patient.live) ? patient.live : {};
    const summary = patientId === activePatientId && isRecord(summaries)
      ? summaries
      : isRecord(patient.summary) ? patient.summary : {};
    const patientEvents = patientId === activePatientId
      ? bagEvents
      : isRecord(patient.bagEvents) ? patient.bagEvents : {};
    const weight = summary.patientWeight ?? live.patientWeight;
    const total = summary.totalUrine ?? live.totalUrine;
    const eventCount = summary.emptyingEvents ?? summary.bagEmptyCount ?? live.bagEmptyCount;
    const row = document.createElement("tr");
    appendCell(row, patientId);
    appendCell(row, weight === null || weight === undefined ? "N/A" : `${formatNumber(weight)} kg`);
    appendCell(row, total === null || total === undefined ? "N/A" : `${formatNumber(total)} mL`);
    const count = readNumber(eventCount);
    appendCell(row, count === null
      ? (patientEvents && Object.keys(patientEvents).length ? String(Object.keys(patientEvents).length) : "N/A")
      : formatNumber(count, 0));
    elements["patient-history-body"].append(row);
  }
}

function listenToConnection() {
  onValue(ref(database, ".info/connected"), (snapshot) => {
    if (snapshot.val() === true) {
      setConnectionStatus("connected", "Firebase connected");
      clearSystemMessage();
    } else {
      setConnectionStatus("", "Connecting to Firebase");
    }
  }, (error) => {
    console.error("Firebase connection status listener failed:", error);
    setConnectionStatus("error", "Firebase connection error");
    showSystemMessage("Could not monitor Firebase connection status. Check your network and database configuration.");
  });
}

function listenToPatients() {
  onValue(ref(database, "urosense/patients"), (snapshot) => {
    const value = snapshot.val();
    patientRecords = isRecord(value) ? value : {};
    if (Object.keys(patientRecords).length === 0) {
      detachActivePatientListeners();
      activePatientId = "";
      elements["patient-title"].textContent = "No patient records";
      elements["patient-weight"].textContent = "N/A";
      elements["bag-empty-count"].textContent = "N/A";
      elements["monitoring-state"].querySelector("span").textContent = "No patient data";
      elements["patient-select"].replaceChildren();
      const option = document.createElement("option");
      option.value = "";
      option.textContent = "No patients found";
      elements["patient-select"].append(option);
      elements["patient-select"].disabled = true;
      renderLiveMetrics(null);
      renderClinicalAlert(null);
      renderPatientHistory();
      renderBagEvents({});
      renderCharts({});
      showSystemMessage("No patient records were found at urosense/patients.");
      return;
    }
    clearSystemMessage();
    renderPatientOptions();
    renderPatientHistory();
  }, (error) => {
    console.error("Unable to read Firebase patient list:", error);
    setConnectionStatus("error", "Patient data unavailable");
    showSystemMessage("Unable to read urosense/patients. Verify database rules and Firebase configuration.");
    elements["patient-select"].disabled = true;
    elements["patient-title"].textContent = "Patient records unavailable";
  });
}

elements["patient-select"].addEventListener("change", (event) => selectPatient(event.target.value));
listenToConnection();
listenToPatients();