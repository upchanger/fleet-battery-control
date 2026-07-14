import React, { useState, useEffect, useRef } from "react";
import {
  MessageSquare,
  Upload,
  RefreshCw,
  AlertTriangle,
  Battery,
  Shield,
  Activity,
  Mic,
  MicOff,
  Send,
  Zap,
  Clock,
  ArrowRight,
  TrendingDown,
  Trash2,
  LineChart as ChartIcon,
  X
} from "lucide-react";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer
} from "recharts";

const API_BASE = "http://localhost:8000";

// Quick-tap question suggestions shown in the chat
const QUICK_QUESTIONS = [
  { label: "What is the fleet status?", icon: "📊" },
  { label: "Which battery is in worst condition?", icon: "⚠️" },
  { label: "What is the average SOH?", icon: "🔋" },
  { label: "How many batteries need replacement?", icon: "🔄" },
  { label: "What is the optimal charge cutoff?", icon: "⚡" },
  { label: "Show anomalies in the fleet.", icon: "🔍" },
];

function App() {
  const [fleetSummary, setFleetSummary] = useState(null);
  const [batteries, setBatteries] = useState([]);
  const [selectedBatteryId, setSelectedBatteryId] = useState(null);
  const [batteryDetail, setBatteryDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [uploadStatus, setUploadStatus] = useState("");
  
  // Voice Assistant State
  const [chatMessages, setChatMessages] = useState([
    { sender: "assistant", text: "Hello! I am CellGuard, your AI fleet protection engine. Upload your battery charging log files on the right, or ask me questions about battery health." }
  ]);
  const [inputText, setInputText] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  
  const recognitionRef = useRef(null);
  const handleSendQueryRef = useRef(null);

  // Speak response using Speech Synthesis
  const speakText = (text) => {
    if ('speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.rate = 1.05;
      
      utterance.onstart = () => setIsSpeaking(true);
      utterance.onend = () => setIsSpeaking(false);
      utterance.onerror = () => setIsSpeaking(false);
      
      window.speechSynthesis.speak(utterance);
    }
  };

  // Send Query to Voice Assistant
  const handleSendQuery = async (queryText) => {
    const txt = queryText || inputText;
    if (!txt || !txt.trim()) return;

    setChatMessages(prev => [...prev, { sender: "user", text: txt }]);
    setInputText("");

    try {
      const res = await fetch(`${API_BASE}/assistant/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: txt })
      });
      
      if (res.ok) {
        const data = await res.json();
        setChatMessages(prev => [...prev, { sender: "assistant", text: data.response }]);
        speakText(data.spoken_response);
      } else {
        const errMsg = "Sorry, there was an error processing your request.";
        setChatMessages(prev => [...prev, { sender: "assistant", text: errMsg }]);
        speakText(errMsg);
      }
    } catch (e) {
      const errMsg = "Connection error. Make sure the backend server is running.";
      setChatMessages(prev => [...prev, { sender: "assistant", text: errMsg }]);
      speakText(errMsg);
    }
  };

  useEffect(() => {
    handleSendQueryRef.current = handleSendQuery;
  });

  // Initialize Speech Recognition (runs once)
  useEffect(() => {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (SpeechRecognition) {
      const rec = new SpeechRecognition();
      rec.continuous = false;
      rec.interimResults = false;
      rec.lang = "en-US";
      
      rec.onresult = (event) => {
        const transcript = event.results[0][0].transcript;
        setInputText(transcript);
        if (handleSendQueryRef.current) {
          handleSendQueryRef.current(transcript);
        }
      };
      
      rec.onerror = (event) => {
        console.error("Speech recognition error:", event.error);
        setIsListening(false);
        if (event.error === 'not-allowed') {
          setChatMessages(prev => [...prev, { 
            sender: "assistant", 
            text: "Microphone access was denied. Please allow microphone permissions in your browser settings and try again." 
          }]);
        }
      };

      rec.onend = () => {
        setIsListening(false);
      };
      
      recognitionRef.current = rec;
    }
  }, []);

  const toggleListening = () => {
    if (!recognitionRef.current) {
      alert("Speech recognition is not supported in this browser. Please try Google Chrome.");
      return;
    }

    if (isListening) {
      recognitionRef.current.stop();
      setIsListening(false);
    } else {
      setIsListening(true);
      try {
        recognitionRef.current.start();
      } catch (e) {
        console.error("Speech recognition start error:", e);
        setIsListening(false);
      }
    }
  };

  const fetchBatteriesList = async () => {
    try {
      const res = await fetch(`${API_BASE}/batteries`);
      if (res.ok) {
        const data = await res.json();
        setBatteries(data);
        if (data.length > 0) {
          setSelectedBatteryId(prev => {
            if (data.includes(prev)) return prev;
            return data[0];
          });
        } else {
          setSelectedBatteryId(null);
          setBatteryDetail(null);
        }
      }
    } catch (e) {
      console.error("Error fetching battery list:", e);
    }
  };

  const fetchFleetData = async () => {
    try {
      setLoading(true);
      const resSummary = await fetch(`${API_BASE}/fleet/summary`);
      if (resSummary.ok) {
        const data = await resSummary.json();
        setFleetSummary(data.total_batteries > 0 ? data : null);
      }
      await fetchBatteriesList();
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  const handleResetDatabase = async () => {
    try {
      setLoading(true);
      setUploadStatus("Resetting database to empty state...");
      await fetch(`${API_BASE}/assistant/query`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: "Wipe all batteries data" })
      });
      setBatteries([]);
      setSelectedBatteryId(null);
      setBatteryDetail(null);
      setFleetSummary(null);
      setUploadStatus("Database cleared!");
      speakText("Database has been cleared.");
    } catch (e) {
      setUploadStatus("Reset failed.");
    } finally {
      setLoading(false);
    }
  };

  const handleSeedFleet = async () => {
    try {
      setLoading(true);
      setUploadStatus("Ingesting NASA PCoE battery datasets...");
      const res = await fetch(`${API_BASE}/fleet/seed-sample`, { method: "POST" });
      const data = await res.json();
      if (res.ok) {
        setUploadStatus("NASA sample batteries successfully seeded!");
        await fetchFleetData();
        speakText("Fleet database seeded successfully. Diagnostic models active.");
      } else {
        setUploadStatus(`Seeding failed: ${data.detail || "Unknown error"}`);
      }
    } catch (e) {
      setUploadStatus(`Seeding failed: ${e.message}`);
    } finally {
      setLoading(false);
    }
  };

  const handleFileUpload = async (event) => {
    const files = event.target.files;
    if (!files || files.length === 0) return;
    
    const formData = new FormData();
    for (let i = 0; i < files.length; i++) {
      formData.append("files", files[i]);
    }
    
    try {
      setLoading(true);
      setUploadStatus("Processing files through feature pipeline...");
      const res = await fetch(`${API_BASE}/batteries/upload`, {
        method: "POST",
        body: formData
      });
      const data = await res.json();
      if (res.ok) {
        setUploadStatus(`Uploaded: ${data.processed_batteries.join(", ")}`);
        await fetchFleetData();
        speakText(`Upload processed successfully. ${data.processed_batteries.length} batteries loaded.`);
      } else {
        setUploadStatus(`Upload failed: ${data.detail?.errors?.join("; ") || data.detail || "Unknown error"}`);
      }
    } catch (e) {
      setUploadStatus(`Upload failed: ${e.message}`);
    } finally {
      setLoading(false);
      event.target.value = "";
    }
  };

  useEffect(() => {
    if (!selectedBatteryId) return;
    
    const fetchBatteryDetail = async () => {
      try {
        const res = await fetch(`${API_BASE}/battery/${selectedBatteryId}`);
        if (res.ok) {
          const data = await res.json();
          setBatteryDetail(data);
        }
      } catch (e) {
        console.error(e);
      }
    };
    
    fetchBatteryDetail();
  }, [selectedBatteryId, batteries]);

  useEffect(() => {
    fetchFleetData();
  }, []);

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column", background: "var(--paper)", position: "relative", overflow: "hidden" }}>
      
      {/* Background hero grid pattern */}
      <div className="hero-bg-grid" style={{ position: "fixed", inset: 0, zIndex: 0, pointerEvents: "none" }} />

      {/* ===== HEADER / NAV ===== */}
      <header style={{
        position: "sticky",
        top: 0,
        zIndex: 40,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "14px 32px",
        background: "rgba(237, 240, 233, 0.88)",
        backdropFilter: "blur(8px)",
        borderBottom: "1px solid var(--grid)",
      }}>
        {/* Brand */}
        <div style={{ display: "flex", alignItems: "center", gap: 10, fontFamily: "var(--font-display)", fontWeight: 700, fontSize: 18, color: "var(--ink)" }}>
          <span style={{ color: "var(--charge)", display: "inline-flex" }}>
            <svg width="22" height="14" viewBox="0 0 22 14" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect x="1" y="1" width="18" height="12" rx="2" stroke="currentColor" strokeWidth="1.4"/>
              <rect x="20" y="4.5" width="1.6" height="5" rx="0.6" fill="currentColor"/>
              <rect x="2.5" y="2.5" width="12" height="9" rx="1" fill="currentColor" opacity="0.9"/>
            </svg>
          </span>
          CellGuard
          <span style={{ fontSize: 9, fontFamily: "var(--font-mono)", letterSpacing: "0.1em", color: "var(--charge)", background: "var(--charge-soft)", padding: "2px 8px", borderRadius: 999, fontWeight: 600 }}>
            AI FLEET
          </span>
        </div>

        {/* Header right controls */}
        <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
          {fleetSummary && (
            <button
              onClick={handleResetDatabase}
              className="btn-danger"
              title="Reset Database to Empty State"
            >
              <Trash2 size={12} />
              Reset Fleet
            </button>
          )}
          <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <span className="dot-live" />
            <span style={{ fontFamily: "var(--font-mono)", fontSize: 10, letterSpacing: "0.1em", color: "var(--ink-soft)" }}>AI ENGAGED</span>
          </div>
        </div>
      </header>

      {/* ===== MAIN LAYOUT ===== */}
      <div style={{
        flex: 1,
        display: "flex",
        flexDirection: "row",
        gap: 24,
        padding: "24px 32px",
        maxWidth: 1100,
        margin: "0 auto",
        width: "100%",
        position: "relative",
        zIndex: 1
      }}>
        
        {/* ===== LEFT COLUMN: Voice Assistant ===== */}
        <section style={{ flex: 1, display: "flex", flexDirection: "column", gap: 16, minHeight: 500 }}>
          
          <div className="paper-panel" style={{ display: "flex", flexDirection: "column", flex: 1, overflow: "hidden" }}>
            
            {/* Voice orb header */}
            <div style={{ padding: "24px 24px 20px", borderBottom: "1px solid var(--grid)", textAlign: "center" }}>
              
              {/* Orb container */}
              <div style={{ height: 112, width: "100%", display: "flex", alignItems: "center", justifyContent: "center", position: "relative", marginBottom: 12 }}>
                
                {/* Listening rings */}
                {isListening && (
                  <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
                    <div className="ring-ping" style={{ position: "absolute", width: 80, height: 80, borderRadius: "50%", border: "2px solid var(--critical)", opacity: 0.4 }} />
                    <div style={{ position: "absolute", width: 64, height: 64, borderRadius: "50%", border: "2px solid var(--critical)", opacity: 0.6 }} />
                  </div>
                )}

                {/* Idle breathing */}
                {!isListening && !isSpeaking && (
                  <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
                    <div style={{ width: 64, height: 64, borderRadius: "50%", background: "var(--charge-soft)", border: "1px solid var(--line)" }} />
                  </div>
                )}

                {/* Central orb */}
                <div style={{
                  width: 56,
                  height: 56,
                  borderRadius: "50%",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  transition: "all 0.3s ease",
                  boxShadow: "0 4px 16px rgba(22,32,27,0.12)",
                  background: isListening ? "var(--critical)" : isSpeaking ? "var(--charge)" : "var(--paper-raised)",
                  border: `1.5px solid ${isListening ? "var(--critical)" : isSpeaking ? "var(--charge)" : "var(--line)"}`,
                  color: isListening || isSpeaking ? "var(--paper)" : "var(--charge)",
                  position: "relative",
                  zIndex: 2
                }}>
                  {isListening ? <MicOff size={20} /> : <Mic size={20} />}
                </div>

                {/* Speaking waveform bars */}
                {isSpeaking && (
                  <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", gap: 4 }}>
                    {Array.from({ length: 10 }).map((_, i) => (
                      <div key={i} className="wave-bar" style={{ width: 3, height: 32, borderRadius: 2 }} />
                    ))}
                  </div>
                )}
              </div>

              <div>
                <h2 style={{ fontFamily: "var(--font-mono)", fontSize: 11, fontWeight: 600, color: "var(--ink-soft)", letterSpacing: "0.12em", textTransform: "uppercase" }}>
                  Voice Assistant
                </h2>
                <p style={{ fontFamily: "var(--font-mono)", fontSize: 10, color: "var(--ink-soft)", marginTop: 4, opacity: 0.7 }}>
                  Click the mic or type. Answers are spoken aloud.
                </p>
              </div>
            </div>

            {/* Chat messages */}
            <div style={{ flex: 1, overflowY: "auto", display: "flex", flexDirection: "column", gap: 12, padding: "16px 20px" }}>
              {chatMessages.map((msg, index) => (
                <div
                  key={index}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    maxWidth: "85%",
                    alignSelf: msg.sender === "user" ? "flex-end" : "flex-start",
                    alignItems: msg.sender === "user" ? "flex-end" : "flex-start"
                  }}
                >
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: 8, color: "var(--ink-soft)", letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 3, paddingInline: 2 }}>
                    {msg.sender}
                  </span>
                  <div className={msg.sender === "user" ? "bubble-user" : "bubble-assistant"}
                    style={{ padding: "10px 14px", fontSize: 12, lineHeight: 1.55 }}
                  >
                    {msg.text}
                  </div>
                </div>
              ))}

              {/* Quick-tap question chips — shown only when no user message sent yet */}
              {chatMessages.filter(m => m.sender === "user").length === 0 && (
                <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 8, alignSelf: "flex-start", width: "100%" }}>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: 9, letterSpacing: "0.1em", color: "var(--ink-soft)", textTransform: "uppercase", paddingInline: 2 }}>QUICK QUESTIONS</span>
                  <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
                    {QUICK_QUESTIONS.map((q, i) => (
                      <QuickChip key={i} question={q} onSend={handleSendQuery} />
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Chat input bar */}
            <div style={{ padding: "12px 20px 16px", borderTop: "1px solid var(--grid)", display: "flex", gap: 8 }}>
              <button
                onClick={toggleListening}
                title={isListening ? "Listening..." : "Tap to speak"}
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  border: `1px solid ${isListening ? "var(--critical)" : "var(--line)"}`,
                  background: isListening ? "var(--critical)" : "var(--paper-raised)",
                  color: isListening ? "var(--paper)" : "var(--charge)",
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  transition: "all 0.2s ease",
                  flexShrink: 0
                }}
              >
                {isListening ? <MicOff size={16} /> : <Mic size={16} />}
              </button>

              <input
                type="text"
                placeholder={isListening ? "Listening..." : "Ask: 'What is the fleet status?' or 'Show health of device'..."}
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleSendQuery()}
                disabled={isListening}
                style={{
                  flex: 1,
                  padding: "10px 14px",
                  borderRadius: 8,
                  border: "1px solid var(--line)",
                  background: "var(--paper-raised)",
                  color: "var(--ink)",
                  fontFamily: "var(--font-body)",
                  fontSize: 12,
                  outline: "none",
                  transition: "border-color 0.2s ease"
                }}
              />

              <button
                onClick={() => handleSendQuery()}
                disabled={isListening}
                style={{
                  padding: "10px 14px",
                  borderRadius: 8,
                  background: "var(--ink)",
                  color: "var(--paper)",
                  border: "none",
                  cursor: "pointer",
                  display: "flex",
                  alignItems: "center",
                  transition: "background 0.15s ease",
                  flexShrink: 0
                }}
                onMouseEnter={e => e.currentTarget.style.background = "var(--charge)"}
                onMouseLeave={e => e.currentTarget.style.background = "var(--ink)"}
              >
                <Send size={14} />
              </button>
            </div>
          </div>

          {/* Fleet Summary strip — only when populated */}
          {fleetSummary && (
            <div className="paper-panel" style={{ padding: "16px 24px", display: "flex", justifyContent: "space-between", alignItems: "center", gap: 24 }}>
              {[
                { label: "MANAGED FLEET", value: `${fleetSummary.total_batteries}`, unit: "devices", color: "var(--ink)" },
                { label: "AVG. SOH", value: `${(fleetSummary.avg_soh * 100).toFixed(1)}%`, color: "var(--charge)" },
                { label: "MEAN RUL", value: `${Math.round(fleetSummary.avg_rul)}`, unit: "cyc", color: "var(--volt)" },
                { label: "ALERTS", value: `${fleetSummary.critical_count + fleetSummary.warning_count}`, color: fleetSummary.critical_count > 0 ? "var(--critical)" : fleetSummary.warning_count > 0 ? "var(--warn)" : "var(--charge)" }
              ].map((item, i) => (
                <div key={i} style={{ display: "flex", flexDirection: "column", gap: 2, borderLeft: i > 0 ? "1px solid var(--grid)" : "none", paddingLeft: i > 0 ? 20 : 0 }}>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: 9, letterSpacing: "0.1em", color: "var(--ink-soft)", textTransform: "uppercase" }}>{item.label}</span>
                  <span style={{ fontFamily: "var(--font-display)", fontSize: 22, fontWeight: 700, color: item.color, lineHeight: 1.1 }}>
                    {item.value}
                    {item.unit && <span style={{ fontFamily: "var(--font-body)", fontSize: 11, fontWeight: 400, color: "var(--ink-soft)", marginLeft: 4 }}>{item.unit}</span>}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* ===== RIGHT COLUMN: Ingestion & Device List ===== */}
        <section style={{ width: 360, display: "flex", flexDirection: "column", gap: 16, flexShrink: 0 }}>
          
          {/* File Upload card */}
          <div className="paper-panel" style={{ padding: "24px", display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center" }}>
            
            <div style={{ color: "var(--charge)", marginBottom: 8 }}>
              <Upload size={24} />
            </div>
            <h3 style={{ fontFamily: "var(--font-display)", fontSize: 15, fontWeight: 700, color: "var(--ink)", marginBottom: 4 }}>
              Battery Log Ingestion
            </h3>
            <p style={{ fontFamily: "var(--font-body)", fontSize: 12, color: "var(--ink-soft)", marginBottom: 20, lineHeight: 1.5 }}>
              Upload raw charging logs to process features and update health estimates.
            </p>

            {/* Drop zone */}
            <div className="upload-drop" style={{ width: "100%", padding: "20px 16px", display: "flex", flexDirection: "column", alignItems: "center", gap: 6, cursor: "pointer", position: "relative" }}>
              <input
                type="file"
                multiple
                accept=".csv"
                onChange={handleFileUpload}
                style={{ position: "absolute", inset: 0, width: "100%", height: "100%", opacity: 0, cursor: "pointer" }}
              />
              <Upload size={18} style={{ color: "var(--ink-soft)" }} />
              <span style={{ fontFamily: "var(--font-mono)", fontSize: 11, fontWeight: 600, color: "var(--ink-soft)", letterSpacing: "0.04em" }}>SELECT CSV FILE LOGS</span>
            </div>

            {/* Upload status */}
            {uploadStatus && (
              <div style={{ marginTop: 12, padding: "10px 14px", background: "var(--charge-soft)", border: "1px solid rgba(31,122,92,0.25)", borderRadius: 6, fontSize: 11, color: "var(--charge)", width: "100%", fontFamily: "var(--font-mono)", letterSpacing: "0.02em" }}>
                {uploadStatus}
              </div>
            )}

            {/* Action buttons */}
            <div style={{ marginTop: 16, paddingTop: 16, borderTop: "1px solid var(--grid)", width: "100%" }}>
              {!fleetSummary ? (
                <button onClick={handleSeedFleet} className="btn-charge" style={{ width: "100%", justifyContent: "center" }}>
                  <RefreshCw size={12} style={{ animation: loading ? "spin 1s linear infinite" : "none" }} />
                  Use NASA Sample Fleet
                </button>
              ) : (
                <button onClick={handleResetDatabase} className="btn-danger" style={{ width: "100%", justifyContent: "center" }}>
                  <Trash2 size={12} />
                  Reset & Clear Database
                </button>
              )}
            </div>
          </div>

          {/* Ingested Devices List */}
          {batteries.length > 0 && (
            <div className="paper-panel" style={{ padding: "16px", display: "flex", flexDirection: "column", flex: 1, overflow: "hidden" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                <span className="dot-live" />
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 10, letterSpacing: "0.12em", color: "var(--ink-soft)", textTransform: "uppercase" }}>
                  Ingested Device List
                </span>
                <span style={{ marginLeft: "auto", fontFamily: "var(--font-mono)", fontSize: 10, color: "var(--charge)", fontWeight: 600 }}>
                  {batteries.length} unit{batteries.length !== 1 ? "s" : ""}
                </span>
              </div>
              
              <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 300, overflowY: "auto", paddingRight: 2 }}>
                {batteries.map((bid) => (
                  <CompactBatteryRow 
                    key={bid} 
                    id={bid} 
                    isActive={selectedBatteryId === bid} 
                    onSelect={() => setSelectedBatteryId(bid)} 
                  />
                ))}
              </div>
            </div>
          )}

        </section>
      </div>

      {/* ===== DETAIL MODAL ===== */}
      {selectedBatteryId && batteryDetail && (
        <div style={{
          position: "fixed",
          inset: 0,
          zIndex: 50,
          background: "rgba(16, 32, 26, 0.45)",
          backdropFilter: "blur(6px)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 16
        }}>
          <div style={{
            background: "var(--paper-raised)",
            borderRadius: 14,
            maxWidth: 520,
            width: "100%",
            padding: 28,
            border: "1px solid var(--line)",
            boxShadow: "0 24px 60px rgba(16, 32, 26, 0.25)",
            position: "relative"
          }}>
            
            {/* Close button */}
            <button
              onClick={() => setSelectedBatteryId(null)}
              style={{
                position: "absolute",
                top: 16,
                right: 16,
                padding: "6px 8px",
                borderRadius: 6,
                border: "1px solid var(--line)",
                background: "transparent",
                color: "var(--ink-soft)",
                cursor: "pointer",
                transition: "all 0.15s ease"
              }}
              onMouseEnter={e => { e.currentTarget.style.background = "var(--grid)"; e.currentTarget.style.color = "var(--ink)"; }}
              onMouseLeave={e => { e.currentTarget.style.background = "transparent"; e.currentTarget.style.color = "var(--ink-soft)"; }}
            >
              <X size={14} />
            </button>

            {/* Modal header */}
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 20, paddingBottom: 16, borderBottom: "1px solid var(--grid)", paddingRight: 32 }}>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
                  <span className="dot-live" />
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--ink-soft)", letterSpacing: "0.06em" }}>LIVE DIAGNOSTIC</span>
                </div>
                <h3 style={{ fontFamily: "var(--font-display)", fontSize: 17, fontWeight: 700, color: "var(--ink)" }}>
                  Device {batteryDetail.battery_id}
                </h3>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 10, fontWeight: 600, letterSpacing: "0.1em", textTransform: "uppercase", padding: "3px 10px", borderRadius: 999, display: "inline-block", marginTop: 6 }}
                  className={batteryDetail.alert_level === "good" ? "status-good" : batteryDetail.alert_level === "warning" ? "status-warning" : "status-critical"}
                >
                  {batteryDetail.alert_level} state
                </span>
              </div>
              <div style={{ textAlign: "right" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 9, letterSpacing: "0.08em", color: "var(--ink-soft)", textTransform: "uppercase", display: "block" }}>STATE OF HEALTH</span>
                <span style={{ fontFamily: "var(--font-display)", fontSize: 32, fontWeight: 700, color: "var(--charge)", lineHeight: 1.1 }}>
                  {(batteryDetail.current_soh * 100).toFixed(1)}%
                </span>
              </div>
            </div>

            {/* SOH Fade chart */}
            <div style={{ height: 176, width: "100%", marginBottom: 16 }}>
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={batteryDetail.history}>
                  <defs>
                    <linearGradient id="sohGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#1F7A5C" stopOpacity={0.25}/>
                      <stop offset="95%" stopColor="#1F7A5C" stopOpacity={0}/>
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--grid)" />
                  <XAxis dataKey="cycle_number" stroke="var(--ink-soft)" fontSize={9} fontFamily="var(--font-mono)" />
                  <YAxis domain={[0.6, 1.0]} tickFormatter={(val) => `${(val * 100).toFixed(0)}%`} stroke="var(--ink-soft)" fontSize={9} fontFamily="var(--font-mono)" />
                  <Tooltip
                    contentStyle={{
                      background: "var(--paper-raised)",
                      border: "1px solid var(--line)",
                      borderRadius: 8,
                      fontFamily: "var(--font-mono)",
                      fontSize: 11,
                      color: "var(--ink)"
                    }}
                  />
                  <Area type="monotone" dataKey="soh" name="SOH Estimate" stroke="var(--charge)" strokeWidth={2} fillOpacity={1} fill="url(#sohGrad)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>

            {/* Stats grid */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, background: "var(--paper)", border: "1px solid var(--grid)", borderRadius: 10, padding: 14, marginBottom: 16 }}>
              <div style={{ textAlign: "center" }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 9, letterSpacing: "0.08em", color: "var(--ink-soft)", textTransform: "uppercase", display: "block", marginBottom: 4 }}>Remaining Useful Life</span>
                <span style={{ fontFamily: "var(--font-display)", fontSize: 20, fontWeight: 700, color: "var(--volt)" }}>{batteryDetail.current_rul} <span style={{ fontSize: 12, fontWeight: 400, color: "var(--ink-soft)" }}>cycles</span></span>
              </div>
              <div style={{ textAlign: "center", borderLeft: "1px solid var(--grid)", paddingLeft: 12 }}>
                <span style={{ fontFamily: "var(--font-mono)", fontSize: 9, letterSpacing: "0.08em", color: "var(--ink-soft)", textTransform: "uppercase", display: "block", marginBottom: 4 }}>Recommended Cutoff</span>
                <span style={{ fontFamily: "var(--font-display)", fontSize: 20, fontWeight: 700, color: "var(--charge)" }}>{batteryDetail.recommended_cutoff}%</span>
              </div>
            </div>

            {/* Footer row */}
            <div style={{ display: "flex", gap: 24, paddingTop: 12, borderTop: "1px solid var(--grid)", fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--ink-soft)", justifyContent: "space-between", alignItems: "center" }}>
              <span>Heat Rise: {batteryDetail.latest_temp.toFixed(1)}°C</span>
              <span>Efficiency: {(batteryDetail.charging_efficiency * 100).toFixed(1)}%</span>
              <button
                style={{ display: "flex", alignItems: "center", gap: 4, color: "var(--charge)", background: "none", border: "none", cursor: "pointer", fontFamily: "var(--font-mono)", fontSize: 11, fontWeight: 600 }}
                onClick={() => setSelectedBatteryId(null)}
              >
                Close <ArrowRight size={10} />
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ===== FOOTER ===== */}
      <footer style={{
        background: "var(--pcb)",
        color: "var(--pcb-text)",
        padding: "20px 32px",
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        borderTop: "1px solid var(--pcb-line)",
        flexShrink: 0,
        zIndex: 10,
        position: "relative"
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontFamily: "var(--font-display)", fontWeight: 700, fontSize: 14 }}>
          <span style={{ color: "var(--pcb-trace)" }}>
            <svg width="18" height="11" viewBox="0 0 22 14" fill="none">
              <rect x="1" y="1" width="18" height="12" rx="2" stroke="currentColor" strokeWidth="1.4"/>
              <rect x="20" y="4.5" width="1.6" height="5" rx="0.6" fill="currentColor"/>
              <rect x="2.5" y="2.5" width="12" height="9" rx="1" fill="currentColor"/>
            </svg>
          </span>
          CellGuard
          <span style={{ fontFamily: "var(--font-body)", fontWeight: 400, fontSize: 12, opacity: 0.6, marginLeft: 4 }}>— Predict. Protect. Prolong.</span>
        </div>
        <div style={{ fontFamily: "var(--font-mono)", fontSize: 10, opacity: 0.55, display: "flex", gap: 24 }}>
          <span>NASA PCoE Ames Battery Dataset</span>
          <span>XGBoost SOH: 2.62% MAE · RUL: 3.53 cyc MAE</span>
        </div>
      </footer>
    </div>
  );
}

// ===== Compact Battery Row Subcomponent =====
function CompactBatteryRow({ id, isActive, onSelect }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchSummary = async () => {
      try {
        const res = await fetch(`${API_BASE}/battery/${id}`);
        if (res.ok) {
          const detail = await res.json();
          setData(detail);
        }
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    };
    fetchSummary();
  }, [id]);

  if (loading) {
    return (
      <div style={{ height: 42, background: "var(--paper)", borderRadius: 8, border: "1px solid var(--grid)", opacity: 0.6 }} />
    );
  }

  if (!data) return null;

  const isOptimal = data.alert_level === "good";
  const isWarning = data.alert_level === "warning";

  const dotColor = isOptimal ? "var(--charge)" : isWarning ? "var(--warn)" : "var(--critical)";
  const statusClass = isOptimal ? "status-good" : isWarning ? "status-warning" : "status-critical";

  return (
    <div
      onClick={onSelect}
      className="paper-panel-hover"
      style={{
        padding: "10px 14px",
        borderRadius: 8,
        border: `1px solid ${isActive ? "var(--charge)" : "var(--line)"}`,
        background: isActive ? "var(--charge-soft)" : "var(--paper-raised)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        cursor: "pointer",
        transition: "all 0.18s ease"
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span style={{ width: 6, height: 6, borderRadius: "50%", background: dotColor, flexShrink: 0, display: "inline-block" }} />
        <span style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 600, color: "var(--ink)" }}>Device {id}</span>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <span style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 700, color: "var(--ink)" }}>
          {(data.current_soh * 100).toFixed(0)}%
        </span>
        <span className={statusClass} style={{ fontFamily: "var(--font-mono)", fontSize: 8, fontWeight: 700, letterSpacing: "0.1em", textTransform: "uppercase", padding: "2px 8px", borderRadius: 999 }}>
          {data.alert_level}
        </span>
        <ChartIcon size={12} style={{ color: "var(--ink-soft)" }} />
      </div>
    </div>
  );
}

// ===== QuickChip — one-tap preset question pill =====
function QuickChip({ question, onSend }) {
  const [hovered, setHovered] = React.useState(false);

  return (
    <button
      onClick={() => onSend(question.label)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        padding: "9px 16px",
        borderRadius: 999,
        border: `1.5px solid ${hovered ? "var(--charge)" : "var(--line)"}`,
        background: hovered ? "var(--charge-soft)" : "var(--paper-raised)",
        color: hovered ? "var(--charge)" : "var(--ink-soft)",
        cursor: "pointer",
        fontFamily: "var(--font-body)",
        fontSize: 12,
        fontWeight: 500,
        textAlign: "left",
        transition: "all 0.18s ease",
        width: "100%",
        boxShadow: hovered ? "0 2px 10px rgba(31,122,92,0.12)" : "0 1px 4px rgba(22,32,27,0.05)"
      }}
    >
      <span style={{ fontSize: 14, flexShrink: 0 }}>{question.icon}</span>
      <span style={{ flex: 1 }}>{question.label}</span>
      <svg
        width="12"
        height="12"
        viewBox="0 0 12 12"
        fill="none"
        style={{ flexShrink: 0, opacity: hovered ? 1 : 0.4, transition: "opacity 0.18s ease", color: "var(--charge)" }}
      >
        <path d="M2 6h8M7 3l3 3-3 3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/>
      </svg>
    </button>
  );
}

export default App;

