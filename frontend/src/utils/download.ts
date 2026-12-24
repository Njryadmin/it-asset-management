/**
 * Trigger a browser download for an already-fetched Blob.
 * Used by the axios-based download helpers so every authenticated download
 * goes through the shared request instance (Authorization header, error handling).
 */
export function saveBlob(blob: Blob, filename: string) {
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.style.display = 'none'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}
