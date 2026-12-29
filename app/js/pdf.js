// Load PDF.js only when the first local PDF arrives.
export async function readPdf(file, progress) {
  const pdf = await import("../pdfjs/pdf.min.mjs")
  const assets = new URL("../pdfjs/", import.meta.url).href
  pdf.GlobalWorkerOptions.workerSrc = assets + "pdf.worker.min.mjs"
  const task = pdf.getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
    isEvalSupported: false, useWasm: false, cMapPacked: true,
    standardFontDataUrl: assets + "standard_fonts/", cMapUrl: assets + "cmaps/"
  })
  try {
    const doc = await task.promise
    const metadata = await doc.getMetadata()
    const info = metadata.info || {}
    const pages = []
    if (doc.numPages > 400) throw Error("Use a PDF with 400 pages or fewer.")
    for (let i = 1; i <= doc.numPages; i++) {
      progress("Page " + i + " of " + doc.numPages)
      const page = await doc.getPage(i)
      const content = await page.getTextContent()
      pages.push(content.items.map(item => item.str).filter(Boolean).join(" ").replace(/\s+/g, " ").trim())
      page.cleanup()
    }
    const title = String(info.Title || "").trim()
    const paper = {
      title: title && !/^untitled$/i.test(title) ? title : file.name.replace(/\.pdf$/i, ""),
      authors: String(info.Author || ""), pdf: true, pages, source: file.name
    }
    return {papers: [paper], skipped: 0}
  } finally {
    await task.destroy()
  }
}
