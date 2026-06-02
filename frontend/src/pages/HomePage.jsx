import { useState } from "react";

import { uploadImage } from "../api/client";
import UploadBox from "../components/UploadBox";

export default function HomePage({ onUploadComplete, onHistory, onHome }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  async function handleFileSelected(file) {
    setBusy(true);
    setMessage("正在上传图片...");

    try {
      const uploaded = await uploadImage(file);
      setMessage("上传成功。");
      onUploadComplete(uploaded);
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="app-shell single-column">
      <section className="workspace upload-workspace">
        <div className="result-header">
          <div className="masthead">
            <p>Label Vectorizer MVP</p>
            <h1>上传图片转 SVG</h1>
          </div>
          <div className="header-actions">
            <button className="secondary-button" type="button" onClick={onHome}>
              个人首页
            </button>
            <button className="secondary-button" type="button" onClick={onHistory}>
              历史记录
            </button>
          </div>
        </div>
        <UploadBox disabled={busy} onFileSelected={handleFileSelected} />
        {message ? <p className="status">{message}</p> : null}
      </section>
    </main>
  );
}
