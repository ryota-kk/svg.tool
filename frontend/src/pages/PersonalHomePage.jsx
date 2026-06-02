export default function PersonalHomePage({ onOpenVector }) {
  return (
    <main className="site-home">
      <section className="site-hero">
        <p className="site-eyebrow">Personal Tools</p>
        <h1>印前与标签图形小工具</h1>
        <p className="site-intro">
          面向标签印刷、广告制作和图形整理的本地 Web 工具集合。当前主工具是位图转矢量图，用于把 JPG、PNG、
          截图或低清 Logo 整理成可继续编辑的 SVG / PDF。
        </p>
        <div className="site-actions">
          <button className="primary-button" type="button" onClick={onOpenVector}>
            打开位图转矢量图工具
          </button>
          <a className="secondary-link" href="mailto:feedback@example.com">
            试用反馈
          </a>
        </div>
      </section>

      <section className="site-section">
        <h2>工具列表</h2>
        <article className="tool-card">
          <div>
            <h3>位图转矢量图</h3>
            <p>上传 JPG / PNG，生成可在 Adobe Illustrator 中打开和二次编辑的 SVG，并提供 PNG 预览和 PDF 导出。</p>
          </div>
          <button className="secondary-button" type="button" onClick={onOpenVector}>
            进入工具
          </button>
        </article>
      </section>

      <section className="site-grid">
        <div className="site-panel">
          <h2>适合处理</h2>
          <ul>
            <li>黑白 Logo / 图标</li>
            <li>彩色 Logo / 图标</li>
            <li>少色块扁平图</li>
            <li>简单线稿</li>
          </ul>
        </div>
        <div className="site-panel">
          <h2>暂不适合</h2>
          <ul>
            <li>复杂照片</li>
            <li>渐变和复杂阴影</li>
            <li>二维码、条形码</li>
            <li>大量细小文字标签</li>
          </ul>
        </div>
      </section>

      <section className="site-section contact-section">
        <h2>联系与反馈</h2>
        <p>如果你有真实标签图、Logo 图或印前处理场景想试用，可以把问题、样图类型和期望输出反馈给我。</p>
        <a className="secondary-link" href="mailto:feedback@example.com">
          feedback@example.com
        </a>
      </section>
    </main>
  );
}
