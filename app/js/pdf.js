// Some mobile file pickers return a document name without its extension.
export const isPdf = file => !!file && (/\.pdf$/i.test(file.name) || file.type === "application/pdf")

// Null characters in PDF metadata and text cannot be stored by the account API.
const clean = value => String(value || "").replaceAll("\0", "").trim()

// Load PDF.js only when the first local PDF arrives.
export async function readPdf(file, progress) {
  if (file.size > 30 * 1024 * 1024) throw Error("File exceeds 30 MB.")
  if (!file.size) throw Error("This PDF is empty. Download a complete copy and try again.")
  if (typeof Promise.withResolvers !== "function") {
    throw Error("This browser cannot read PDFs. Open this page in an updated Chrome, Firefox or Safari.")
  }
  const pdf = await import("../pdfjs/pdf.min.mjs").catch(() => {
    throw Error("The PDF reader could not load. Check your connection and reload in an updated browser.")
  })
  const assets = new URL("../pdfjs/", import.meta.url).href
  pdf.GlobalWorkerOptions.workerSrc = assets + "pdf.worker.min.mjs"
  const task = pdf.getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
    isEvalSupported: false, useWasm: false, cMapPacked: true,
    standardFontDataUrl: assets + "standard_fonts/", cMapUrl: assets + "cmaps/"
  })
  try {
    const doc = await task.promise
    if (doc.numPages > 400) throw Error("Use a PDF with 400 pages or fewer.")
    const metadata = await doc.getMetadata().catch(() => null)
    const info = metadata?.info || {}
    const pages = []
    for (let i = 1; i <= doc.numPages; i++) {
      progress("Page " + i + " of " + doc.numPages)
      const page = await doc.getPage(i)
      const content = await page.getTextContent()
      pages.push(clean(content.items.map(item => item.str).filter(Boolean).join(" ")).replace(/\s+/g, " "))
      page.cleanup()
    }
    const title = clean(info.Title)
    const paper = {
      title: title && title.length <= 5000 && !/^untitled$/i.test(title) ? title :
        clean(file.name.replace(/\.pdf$/i, "")) || "Untitled paper",
      authors: clean(info.Author), pdf: true, pages, source: file.name
    }
    return {papers: [paper], skipped: 0}
  } catch (error) {
    if (error.name === "PasswordException") throw Error("Password-protected PDF. Choose an unlocked copy.")
    if (error.name === "InvalidPDFException") throw Error("Cannot read this PDF. Check the original file and download it again.")
    throw error
  } finally {
    await task.destroy()
  }
}
