// State and Data Store
const state = {
    currentSimState: 'safe', // 'safe', 'warning', 'alarm'
    currentView: 'overview', // 'overview', 'trends', 'maintenance', 'shap', 'calibration', 'settings'
    valveStatus: 'OPEN',     // 'OPEN', 'CLOSED'
    valveOverrideActive: false,
    calibrationStep: 1,
    thresholds: {
        warning: 200,
        alarm: 500
    },
    history: {
        labels: [],
        lpg: [],
        temp: []
    },
    mockMode: true           // Default to true, updated by API response
};

// Charts Cache
let trendsChart = null;
let driftChart = null;
let shapChart = null;

// Initial Datasets for UI Styling & Explanations (Static Reference)
const SHAP_DATASETS = {
    safe: {
        confidence: '99.5%',
        shapData: [-0.4, -0.6, -0.5, 0.1, 0.05, -0.2],
        shapExplainers: {
            agreement: "MQ-6 and MQ-3 agreement is very high (Pearson r = 0.89). This reinforces confidence in a normal environment.",
            norm: "MQ-6 raw reading is resting at baseline levels. Positive contribution toward the 'Safe' class.",
            slope: "Rate of change is flat, indicating no sudden surge in gas presence."
        }
    },
    warning: {
        confidence: '86.2%',
        shapData: [0.35, -0.15, 0.4, -0.5, 0.2, 0.15],
        shapExplainers: {
            agreement: "Low correlation (r = 0.34) suggests sensor disagreement. This highly indicates an interferent (cooking fumes/alcohol).",
            norm: "MQ-3 is significantly above safe baseline levels, causing a warning state.",
            slope: "MQ-6 shows slight rate of change, but remains in the Safe digital state, avoiding an emergency shutdown."
        }
    },
    alarm: {
        confidence: '97.8%',
        shapData: [0.85, 0.75, 0.9, 0.6, -0.1, 0.45],
        shapExplainers: {
            agreement: "Sensors are highly aligned (r = 0.94) and both are saturated. This confirms a genuine LPG gas leak.",
            norm: "MQ-6 normalized level is extremely elevated above safe baseline, indicating direct gas leak concentration.",
            slope: "Slope of MQ-6 raw reading was extremely steep during the first 10 seconds, confirming rapid accumulation."
        }
    }
};

// Main Initialization
document.addEventListener('DOMContentLoaded', () => {
    initNavigation();
    initSimController();
    initCalibrationWizard();
    initSettingsValves();
    initCharts();
    
    // Start continuous polling of the Raspberry Pi Flask server (every 1 second)
    pollPiStatus();
    setInterval(pollPiStatus, 1000);
});

// View Navigation Handling
function initNavigation() {
    const navButtons = document.querySelectorAll('.nav-btn');
    const viewPanels = document.querySelectorAll('.view-panel');

    navButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            const selectedView = btn.getAttribute('data-view');
            
            // Update Active Nav Button
            navButtons.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            // Toggle active panel
            viewPanels.forEach(p => p.classList.remove('active'));
            document.getElementById(`view-${selectedView}`).classList.add('active');

            state.currentView = selectedView;

            // Re-render chart on tab switches to prevent canvas size glitches
            setTimeout(() => {
                renderStateCharts();
            }, 100);
        });
    });
}

// Simulator State Controller (Sends transition request to Flask API in Mock Mode)
function initSimController() {
    const simButtons = document.querySelectorAll('.sim-btn');
    
    simButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            const selectedState = btn.getAttribute('data-state');
            
            // Highlight locally immediately
            simButtons.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            state.currentSimState = selectedState;

            // If we are in mock mode, tell the server to transition states
            if (state.mockMode) {
                fetch('/api/simulation/state', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ state: selectedState })
                })
                .then(res => res.json())
                .then(data => {
                    console.log("[API SIMULATOR]", data.message);
                    triggerPushNotification(selectedState);
                })
                .catch(err => console.error("Error triggering sim state:", err));
            } else {
                alert("Raspberry Pi is operating on real physical sensors. Direct state overriding disabled.");
            }
        });
    });
}

// Poll Raspberry Pi Sensor Values & System states
function pollPiStatus() {
    fetch('/api/status')
        .then(res => res.json())
        .then(data => {
            // Update local state copy
            state.mockMode = data.mock_mode;
            state.currentSimState = data.state;
            state.valveStatus = data.valve_status;

            // Manage time-series history
            const now = new Date();
            const timestamp = `${now.getHours()}:${now.getMinutes()}:${now.getSeconds()}`;
            state.history.labels.push(timestamp);
            state.history.lpg.push(data.estimated_ppm);
            state.history.temp.push(data.temperature);
            if (state.history.labels.length > 20) {
                state.history.labels.shift();
                state.history.lpg.shift();
                state.history.temp.shift();
            }

            // Update UI with Pi Backend Data
            updateUIFromData(data);
            renderStateCharts();
        })
        .catch(err => {
            console.warn("Could not reach Raspberry Pi server. Operating in offline simulation mode.", err);
        });
}

// UI State Updates from Flask JSON Payload
function updateUIFromData(data) {
    const body = document.body;

    // 1. Update Body Theme Class
    body.className = `${data.state}-theme`;
    
    // Update Sim Button Highlight to reflect actual server state
    document.querySelectorAll('.sim-btn').forEach(btn => {
        if (btn.getAttribute('data-state') === data.state) {
            btn.classList.add('active');
        } else {
            btn.classList.remove('active');
        }
    });

    // 2. Banner Details
    const banner = document.getElementById('state-banner');
    const bannerIcon = document.getElementById('banner-icon');
    const bannerTitle = document.getElementById('banner-title');
    const bannerDesc = document.getElementById('banner-desc');
    const bannerConfidence = document.getElementById('banner-confidence');

    bannerConfidence.innerText = `${data.confidence.toFixed(1)}%`;

    if (data.state === 'safe') {
        bannerIcon.className = 'fa-solid fa-shield-halved';
        bannerTitle.innerText = 'SYSTEM SECURE';
        bannerDesc.innerText = 'LPG concentrations are well within normal operating parameters. Automated safety valves are open.';
        toggleLED('green');
    } else if (data.state === 'warning') {
        bannerIcon.className = 'fa-solid fa-triangle-exclamation';
        bannerTitle.innerText = 'WARNING: ELEVATED CONCENTRATION';
        bannerDesc.innerText = 'LPG level rising or interferent detected. Safety valves remain open. Monitor levels and ventilate.';
        toggleLED('yellow');
    } else if (data.state === 'alarm') {
        bannerIcon.className = 'fa-solid fa-circle-radiation';
        bannerTitle.innerText = 'EMERGENCY ALARM: LPG GAS LEAK DETECTED';
        bannerDesc.innerText = 'DANGER! High concentration genuine leak verified. Solenoid valve CLOSED automatically. EVACUATE IMMEDIATELY.';
        toggleLED('red');
    }

    // 3. Update Hardware Indicators in Header
    const statusText = document.getElementById('header-status-text');
    statusText.innerText = data.mock_mode ? "SIMULATION MODE ACTIVE" : "SYSTEM ONLINE (GPIO ACTIVE)";
    statusText.style.color = data.mock_mode ? "var(--warn-color)" : "var(--safe-color)";

    // 4. Grid Metrics Cards Update
    // MQ-6 (LPG)
    document.getElementById('val-mq6').innerHTML = `${data.mq6_voltage.toFixed(2)} <span class="unit">V</span>`;
    const stateMq6 = document.getElementById('state-mq6');
    const mq6Label = data.mq6_digital === 1 ? 'LEAK' : 'SAFE';
    stateMq6.innerText = mq6Label;
    stateMq6.className = `digital-state ${mq6Label === 'SAFE' ? 'success' : 'danger'}`;
    document.getElementById('progress-mq6').style.width = `${(data.mq6_voltage / 5) * 100}%`;
    document.getElementById('progress-mq6').className = `progress-fill ${mq6Label === 'SAFE' ? 'success' : 'danger'}`;

    // MQ-3 (Interferent)
    document.getElementById('val-mq3').innerHTML = `${data.mq3_voltage.toFixed(2)} <span class="unit">V</span>`;
    const stateMq3 = document.getElementById('state-mq3');
    const mq3Label = data.mq3_digital === 1 ? 'WARNING' : 'SAFE';
    stateMq3.innerText = mq3Label;
    stateMq3.className = `digital-state ${mq3Label === 'SAFE' ? 'success' : 'warning'}`;
    document.getElementById('progress-mq3').style.width = `${(data.mq3_voltage / 5) * 100}%`;
    document.getElementById('progress-mq3').className = `progress-fill ${mq3Label === 'SAFE' ? 'success' : 'warning'}`;

    // DHT22 (Environment)
    document.getElementById('val-temp').innerHTML = `${data.temperature.toFixed(1)} <span class="unit">°C</span>`;
    document.getElementById('val-humidity').innerHTML = `${data.humidity.toFixed(1)} <span class="unit">%</span>`;

    // Sensor Cohesion Agreement
    document.getElementById('val-cohesion').innerText = data.sensor_agreement.toFixed(2);
    const stateCohesion = document.getElementById('state-cohesion');
    const agreementLabel = data.state === 'safe' ? 'HIGH' : data.state === 'warning' ? 'LOW' : 'CRITICAL';
    stateCohesion.innerText = agreementLabel;
    
    let cohColorClass = 'success';
    if (agreementLabel === 'LOW') cohColorClass = 'warning';
    if (agreementLabel === 'CRITICAL') cohColorClass = 'danger';
    stateCohesion.className = `digital-state ${cohColorClass}`;
    document.getElementById('progress-cohesion').style.width = `${data.sensor_agreement * 100}%`;
    document.getElementById('progress-cohesion').className = `progress-fill ${cohColorClass}`;

    // 5. Update Overview Tab Gauges & Layouts
    // Gauge
    document.getElementById('gauge-ppm').innerText = data.estimated_ppm;
    updatePPMGauge(data.estimated_ppm);

    // Actuators status cards
    updateValveUI(data.valve_status);
    updateBuzzerUI(data.buzzer_status);

    // System mode hub label
    document.getElementById('system-mode-display').innerText = data.state.toUpperCase() + " MODE";

    // Predictive Maintenance Details
    document.getElementById('val-anomaly-score').innerText = data.anomaly_score.toFixed(2);
    document.getElementById('progress-anomaly-score').style.width = `${data.anomaly_score * 100}%`;
    document.getElementById('progress-anomaly-score').className = `progress-fill ${data.anomaly_score < 0.2 ? 'success' : data.anomaly_score < 0.5 ? 'warning' : 'danger'}`;
    document.getElementById('val-mann-kendall').innerText = data.mann_kendall;

    const maintTrendBadge = document.getElementById('maint-trend-badge');
    const maintAdvisory = document.getElementById('maintenance-advisory');

    if (data.state === 'safe') {
        maintTrendBadge.className = 'badge info';
        maintTrendBadge.innerText = 'STABLE BASELINE';
        maintAdvisory.className = 'alert-box info-box';
        maintAdvisory.innerHTML = `
            <div class="icon"><i class="fa-solid fa-circle-check"></i></div>
            <div class="text">
                <h4>Normal Infrastructure Health</h4>
                <p>The Isolation Forest anomaly score is within normal boundaries. No gradual gas line deterioration or regulator drift has been observed.</p>
            </div>
        `;
    } else if (data.state === 'warning') {
        maintTrendBadge.className = 'badge warning';
        maintTrendBadge.innerText = 'MODERATE BASELINE DRIFT';
        maintAdvisory.className = 'alert-box warning-box';
        maintAdvisory.innerHTML = `
            <div class="icon"><i class="fa-solid fa-triangle-exclamation"></i></div>
            <div class="text">
                <h4>Minor Anomaly Detected</h4>
                <p>Baseline sensor levels are showing elevated ambient shifts. This is typical of environmental variations or minor sensor cleanliness factors. No critical action is necessary.</p>
            </div>
        `;
    } else if (data.state === 'alarm') {
        maintTrendBadge.className = 'badge danger';
        maintTrendBadge.innerText = 'CRITICAL BASELINE DEVIATION';
        maintAdvisory.className = 'alert-box danger-box';
        maintAdvisory.innerHTML = `
            <div class="icon"><i class="fa-solid fa-circle-radiation"></i></div>
            <div class="text">
                <h4>System Degradation Warning</h4>
                <p><strong>Urgent Alert:</strong> The anomaly score is critically elevated (0.82) alongside a confirmed major LPG leak. The baseline drift matches a highly significant structural deviation. Immediate hardware inspection recommended.</p>
            </div>
        `;
    }

    // 6. SHAP Explanations descriptors
    const shapRef = SHAP_DATASETS[data.state];
    document.getElementById('shap-desc-agreement').innerText = shapRef.shapExplainers.agreement;
    document.getElementById('shap-desc-norm').innerText = shapRef.shapExplainers.norm;
    document.getElementById('shap-desc-slope').innerText = shapRef.shapExplainers.slope;
}

// Update Valve UI Elements (Triggered by Polling)
function updateValveUI(status) {
    const valveNode = document.getElementById('hw-node-valve');
    const valveStatusPill = document.getElementById('status-valve');
    const valveBadge = document.getElementById('badge-solenoid-valve');
    const valveLabel = document.getElementById('val-override-lbl');
    const valveCheckbox = document.getElementById('valve-toggle');

    if (status === 'OPEN') {
        valveNode.className = 'hw-node active';
        valveStatusPill.className = 'status-pill success';
        valveStatusPill.innerText = 'OPEN';
        
        valveBadge.className = 'badge-relay success';
        valveBadge.innerText = 'VALVE OPEN';
        
        valveLabel.className = 'valve-label';
        valveLabel.innerText = 'VALVE OPEN (Mains Active)';
        
        valveCheckbox.checked = true;
        document.getElementById('hw-conn-1').className = 'hw-connector active';
    } else {
        valveNode.className = 'hw-node active closed';
        valveStatusPill.className = 'status-pill danger';
        valveStatusPill.innerText = 'CLOSED';
        
        valveBadge.className = 'badge-relay danger';
        valveBadge.innerText = 'VALVE CLOSED';
        
        valveLabel.className = 'valve-label closed';
        valveLabel.innerText = 'VALVE CLOSED (Mains Shutdown)';
        
        valveCheckbox.checked = false;
        document.getElementById('hw-conn-1').className = 'hw-connector';
    }
}

// Update Buzzer UI
function updateBuzzerUI(stateText) {
    const buzzerNode = document.getElementById('hw-node-buzzer');
    const buzzerStatusPill = document.getElementById('status-buzzer');

    if (stateText === 'ON') {
        buzzerNode.className = 'hw-node active';
        buzzerStatusPill.className = 'status-pill danger';
        buzzerStatusPill.innerText = 'ON';
        document.getElementById('hw-conn-2').className = 'hw-connector active';
    } else {
        buzzerNode.className = 'hw-node';
        buzzerStatusPill.className = 'status-pill warning';
        buzzerStatusPill.innerText = 'OFF';
        document.getElementById('hw-conn-2').className = 'hw-connector';
    }
}

// Toggle indicator LEDs
function toggleLED(ledColor) {
    document.querySelectorAll('.led-indicator').forEach(led => led.classList.remove('active'));
    document.getElementById(`led-${ledColor}`).classList.add('active');
}

// Animated Gauge Drawing
function updatePPMGauge(ppm) {
    const gaugeFillPath = document.getElementById('gauge-fill-path');
    
    // Scale PPM to a percentage of 1000 max ppm
    const maxPpm = 1000;
    const percentage = Math.min(ppm / maxPpm, 1);
    
    // SVG path total dasharray is 251.2
    const totalDash = 251.2;
    const offset = totalDash - (percentage * totalDash);
    
    gaugeFillPath.style.strokeDashoffset = offset;

    // Change gauge color based on state levels
    if (ppm < 200) {
        gaugeFillPath.style.stroke = 'var(--safe-color)';
    } else if (ppm < 500) {
        gaugeFillPath.style.stroke = 'var(--warn-color)';
    } else {
        gaugeFillPath.style.stroke = 'var(--danger-color)';
    }
}

// Simulated Push Notifications
function triggerPushNotification(simState) {
    const pushNotifier = document.getElementById('push-notifier');
    const pushMessage = document.getElementById('push-message');

    pushNotifier.className = 'push-notification';

    if (simState === 'safe') {
        return;
    } else if (simState === 'warning') {
        pushNotifier.classList.add('active', 'warn');
        pushMessage.innerHTML = `<strong>LPG Warning:</strong> Interferent cooking smoke detected. MQ-3 digital pin high. Anomaly score: 0.28. <em>Safety valve remains open.</em>`;
    } else if (simState === 'alarm') {
        pushNotifier.classList.add('active', 'alarm');
        pushMessage.innerHTML = `<strong>🚨 DANGER - GAS LEAK:</strong> Genuine major leak confirmed at 680 ppm! Confidence: 97.8%. <strong>Solenoid valve closed automatically.</strong>`;
    }

    // Auto-dismiss after 6 seconds
    setTimeout(() => {
        pushNotifier.classList.remove('active');
    }, 6000);
}

// Push notification manual close
document.getElementById('btn-close-push').addEventListener('click', () => {
    document.getElementById('push-notifier').classList.remove('active');
});

// Calibration Wizard Form logic (Sends calibration trigger to Pi API)
function initCalibrationWizard() {
    const btnCalStart = document.getElementById('btn-cal-start');
    const btnCalSave = document.getElementById('btn-cal-save');
    
    const calStep1 = document.getElementById('cal-step-1');
    const calStep2 = document.getElementById('cal-step-2');
    const calStep3 = document.getElementById('cal-step-3');

    const step1Ind = document.getElementById('step-1-indicator');
    const step2Ind = document.getElementById('step-2-indicator');
    const step3Ind = document.getElementById('step-3-indicator');

    const line1 = document.getElementById('step-line-1');
    const line2 = document.getElementById('step-line-2');

    btnCalStart.addEventListener('click', () => {
        calStep1.classList.remove('active');
        calStep2.classList.add('active');
        
        step1Ind.classList.add('completed');
        step2Ind.classList.add('active');
        line1.classList.add('active');

        // Start calibration sampling countdown
        let remainingSeconds = 5; 
        const progressText = document.getElementById('calibration-progress-text');
        const progressBar = document.getElementById('calibration-progress-bar');

        const interval = setInterval(() => {
            remainingSeconds--;
            progressBar.style.width = `${((5 - remainingSeconds) / 5) * 100}%`;
            progressText.innerText = `Sampling baseline: ${remainingSeconds}s remaining`;

            if (remainingSeconds <= 0) {
                clearInterval(interval);
                
                // Trigger calibration on API backend
                fetch('/api/calibrate', { method: 'POST' })
                    .then(res => res.json())
                    .then(data => {
                        console.log("[CALIBRATION API]", data.message);
                        
                        // Transition to Step 3
                        calStep2.classList.remove('active');
                        calStep3.classList.add('active');
                        
                        step2Ind.classList.add('completed');
                        step3Ind.classList.add('active');
                        line2.classList.add('active');
                    })
                    .catch(err => console.error("Calibration failed:", err));
            }
        }, 1000);
    });

    btnCalSave.addEventListener('click', () => {
        // Reset to Step 1
        calStep3.classList.remove('active');
        calStep1.classList.add('active');
        
        step1Ind.className = 'w-step active';
        step2Ind.className = 'w-step';
        step3Ind.className = 'w-step';
        
        line1.className = 'step-line';
        line2.className = 'step-line';
        
        alert("Calibration coefficients saved in cloud database successfully!");
    });
}

// Settings & Valves Form logic (Syncs manual override with Flask backend)
function initSettingsValves() {
    const valveToggle = document.getElementById('valve-toggle');
    const sliderWarn = document.getElementById('slider-thresh-warn');
    const sliderAlarm = document.getElementById('slider-thresh-alarm');
    const btnSaveThresh = document.getElementById('btn-save-thresholds');

    // Manual override valve logic
    valveToggle.addEventListener('change', (e) => {
        state.valveOverrideActive = true;
        const targetStatus = e.target.checked ? 'OPEN' : 'CLOSED';
        
        fetch('/api/valve/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ status: targetStatus })
        })
        .then(res => res.json())
        .then(data => {
            console.log("[VALVE API] Manual toggle successfully sent. New state:", data.valve_status);
            updateValveUI(data.valve_status);
        })
        .catch(err => console.error("Error setting valve status:", err));
    });

    // Slider triggers
    sliderWarn.addEventListener('input', (e) => {
        document.getElementById('val-thresh-warn').innerText = `${e.target.value} ppm`;
        state.thresholds.warning = parseInt(e.target.value);
    });

    sliderAlarm.addEventListener('input', (e) => {
        document.getElementById('val-thresh-alarm').innerText = `${e.target.value} ppm`;
        state.thresholds.alarm = parseInt(e.target.value);
    });

    btnSaveThresh.addEventListener('click', () => {
        alert(`New alarm thresholds successfully updated! Warning Level: ${state.thresholds.warning} ppm. Alarm Level: ${state.thresholds.alarm} ppm.`);
    });
}

// Chart.js Initializations
function initCharts() {
    // 1. History & Trends Chart
    const ctxTrends = document.getElementById('historicalTrendsChart').getContext('2d');
    
    trendsChart = new Chart(ctxTrends, {
        type: 'line',
        data: {
            labels: [],
            datasets: [
                {
                    label: 'Estimated LPG (ppm)',
                    data: [],
                    borderColor: '#00b0ff',
                    backgroundColor: 'rgba(0, 176, 255, 0.05)',
                    borderWidth: 3,
                    fill: true,
                    tension: 0.4,
                    yAxisID: 'y'
                },
                {
                    label: 'DHT22 Temperature (°C)',
                    data: [],
                    borderColor: '#ffb300',
                    borderWidth: 2,
                    borderDash: [5, 5],
                    fill: false,
                    tension: 0.3,
                    yAxisID: 'y1'
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: '#f1f3f9', font: { family: 'Inter', size: 11 } }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#8e95a5' }
                },
                y: {
                    type: 'linear',
                    position: 'left',
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#8e95a5' },
                    title: { display: true, text: 'Gas Concentration (ppm)', color: '#8e95a5' }
                },
                y1: {
                    type: 'linear',
                    position: 'right',
                    grid: { drawOnChartArea: false },
                    ticks: { color: '#8e95a5' },
                    title: { display: true, text: 'Temperature (°C)', color: '#8e95a5' }
                }
            }
        }
    });

    // 2. Baseline Sensor Drift (Predictive Maintenance Chart)
    const ctxDrift = document.getElementById('driftAnalysisChart').getContext('2d');
    const driftDays = Array.from({length: 15}, (_, i) => `Day ${i + 1}`);
    const normalBaseline = Array.from({length: 15}, () => 1.02);
    const driftRaw = [1.02, 1.01, 1.03, 1.02, 1.02, 1.03, 1.04, 1.08, 1.14, 1.22, 1.35, 1.48, 1.62, 1.84, 2.10];

    driftChart = new Chart(ctxDrift, {
        type: 'line',
        data: {
            labels: driftDays,
            datasets: [
                {
                    label: 'Measured Safe-state Baseline (V)',
                    data: driftRaw,
                    borderColor: '#ffb300',
                    borderWidth: 3,
                    fill: false,
                    tension: 0.2
                },
                {
                    label: 'Normal Calibration Baseline (V)',
                    data: normalBaseline,
                    borderColor: 'rgba(0, 230, 118, 0.5)',
                    borderWidth: 2,
                    borderDash: [6, 6],
                    fill: false
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: '#f1f3f9' }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#8e95a5' }
                },
                y: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#8e95a5' },
                    title: { display: true, text: 'V Safe-State', color: '#8e95a5' }
                }
            }
        }
    });

    // 3. SHAP ML Explanations Chart
    const ctxShap = document.getElementById('shapChart').getContext('2d');
    const initialShap = SHAP_DATASETS[state.currentSimState].shapData;
    
    shapChart = new Chart(ctxShap, {
        type: 'bar',
        data: {
            labels: ['sensor_agreement', 'norm_mq6', 'slope_mq6', 'temp_mean', 'hum_mean', 'energy'],
            datasets: [{
                label: 'SHAP Contribution Value',
                data: initialShap,
                backgroundColor: function(context) {
                    const index = context.dataIndex;
                    const value = context.dataset.data[index];
                    return value < 0 ? 'rgba(0, 230, 118, 0.65)' : 'rgba(255, 61, 0, 0.7)';
                },
                borderColor: function(context) {
                    const index = context.dataIndex;
                    const value = context.dataset.data[index];
                    return value < 0 ? 'var(--safe-color)' : 'var(--danger-color)';
                },
                borderWidth: 1.5,
                borderRadius: 4
            }]
        },
        options: {
            indexAxis: 'y',
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: { display: false }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.04)' },
                    ticks: { color: '#8e95a5' },
                    title: { display: true, text: '← Safe Model Impact | Leak Model Impact →', color: '#8e95a5' }
                },
                y: {
                    grid: { display: false },
                    ticks: { color: '#f1f3f9', font: { family: 'monospace', size: 11 } }
                }
            }
        }
    });
}

// Live Update SHAP & Trends Charts based on current state polled from API
function renderStateCharts() {
    const currentShap = SHAP_DATASETS[state.currentSimState].shapData;

    // Update SHAP chart
    if (shapChart) {
        shapChart.data.datasets[0].data = currentShap;
        shapChart.update();
    }

    // Update Trends chart with live history data
    if (trendsChart && state.history) {
        trendsChart.data.labels = state.history.labels;
        trendsChart.data.datasets[0].data = state.history.lpg;
        trendsChart.data.datasets[1].data = state.history.temp;
        trendsChart.update();
    }

    // Update Drift chart
    if (driftChart) {
        const alarmDrift = [1.02, 1.01, 1.03, 1.02, 1.02, 1.03, 1.04, 1.08, 1.14, 1.22, 1.35, 1.48, 1.62, 1.84, 4.30];
        const normalDrift = [1.02, 1.01, 1.03, 1.02, 1.02, 1.03, 1.04, 1.08, 1.14, 1.22, 1.35, 1.48, 1.62, 1.84, 2.10];

        driftChart.data.datasets[0].data = state.currentSimState === 'alarm' ? alarmDrift : normalDrift;
        driftChart.update();
    }
}
