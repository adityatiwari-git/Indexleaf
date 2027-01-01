import { newId } from "./ids.js"
import { parseReferences, restoreBackup } from "./references.js"
import { readPdf, isPdf } from "./pdf.js"

// Process files sequentially. A broken file should not block the rest of a batch.
export async function readBatch(files, progress) {
  const papers = [], attachments = [], messages = []
  if (files.length > 30) throw Error("Choose up to 30 files at a time.")
  let bytes = 0
  for (const file of files) {
    try {
      if (file.size > 30 * 1024 * 1024) throw Error("File exceeds 30 MB.")
      bytes += file.size
      if (bytes > 100 * 1024 * 1024) throw Error("Import the remaining files in a separate batch.")
      progress(file.name)
      let result
      if (isPdf(file)) {
        result = await readPdf(file, page => progress(file.name + " · " + page))
        if (!result.papers[0].pages.some(Boolean)) messages.push(file.name + " has no searchable text.")
      } else if (/\.json$/i.test(file.name)) {
        result = restoreBackup(await file.text())
      } else result = parseReferences(await file.text())
      if (result.skipped) messages.push(file.name + " skipped " + result.skipped + " rows without a title.")
      for (const paper of result.papers) {
        const id = newId()
        papers.push({ source: file.name, ...paper, id })
        if (paper.pdf) attachments.push([id, file])
      }
    } catch (error) {
      messages.push(file.name + " — " + error.message)
    }
  }
  return { papers, attachments, messages }
}
