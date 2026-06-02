import { useEffect, useState } from "react";

import HistoryPage from "./pages/HistoryPage";
import HomePage from "./pages/HomePage";
import PersonalHomePage from "./pages/PersonalHomePage";
import ResultPage from "./pages/ResultPage";
import "./styles/app.css";

const LAST_UPLOAD_KEY = "label-vectorizer:last-upload";

function getRoute() {
  if (window.location.pathname.startsWith("/history")) return "history";
  if (window.location.pathname.startsWith("/result")) return "result";
  if (window.location.pathname.startsWith("/vector")) return "vector";
  return "home";
}

function getTaskIdFromPath() {
  const match = window.location.pathname.match(/^\/result\/([^/]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function getInitialUpload() {
  const stored = window.sessionStorage.getItem(LAST_UPLOAD_KEY);
  return stored ? JSON.parse(stored) : null;
}

export default function App() {
  const [page, setPage] = useState(getRoute);
  const [upload, setUpload] = useState(getInitialUpload);
  const [taskId, setTaskId] = useState(getTaskIdFromPath);

  useEffect(() => {
    function handlePopState() {
      setPage(getRoute());
      setTaskId(getTaskIdFromPath());
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  function navigate(path, nextPage = getRoute()) {
    window.history.pushState({}, "", path);
    setPage(nextPage);
    setTaskId(getTaskIdFromPath());
  }

  function handleUploadComplete(nextUpload) {
    setUpload(nextUpload);
    window.sessionStorage.setItem(LAST_UPLOAD_KEY, JSON.stringify(nextUpload));
    window.history.pushState({}, "", `/result/${nextUpload.task_id}`);
    setTaskId(nextUpload.task_id);
    setPage("result");
  }

  function openHome() {
    setUpload(null);
    navigate("/", "home");
  }

  function openVector() {
    navigate("/vector", "vector");
  }

  function openHistory() {
    navigate("/history", "history");
  }

  function openResult(nextTaskId, nextTask = null) {
    if (nextTask) {
      setUpload(nextTask);
      window.sessionStorage.setItem(LAST_UPLOAD_KEY, JSON.stringify(nextTask));
    }
    window.history.pushState({}, "", `/result/${nextTaskId}`);
    setTaskId(nextTaskId);
    setPage("result");
  }

  if (page === "history") {
    return <HistoryPage onBack={openVector} onOpenTask={openResult} />;
  }

  if (page === "result") {
    return <ResultPage upload={upload} taskId={taskId} onBack={openVector} onHistory={openHistory} />;
  }

  if (page === "vector") {
    return <HomePage onUploadComplete={handleUploadComplete} onHistory={openHistory} onHome={openHome} />;
  }

  return <PersonalHomePage onOpenVector={openVector} />;
}
