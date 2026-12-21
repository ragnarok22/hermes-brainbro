import { Button, Codicon } from '@hermes/plugin-sdk'
import { useMemo } from 'react'

export type FileInfo = {
  id: string
  kind?: 'image' | 'audio' | 'video' | 'file'
  filename?: string
  size?: number
}

// Recognize only BrainBro's inline attachment syntax. No URL from the note
// is opened or used as a resource, including links that look like images.
const attachment =
  /(?<!\\)!\[((?:[^[\]\\\r\n]|\\[\\[\]]){0,255})\]\(attachments\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.([a-z0-9]{1,5})\)/g
const labels = { image: 'Image', audio: 'Audio', video: 'Video', file: 'File' }
const icons = {
  image: 'file-media',
  audio: 'unmute',
  video: 'device-camera-video',
  file: 'file',
}

function category(extension: string) {
  if (
    [
      'png',
      'jpg',
      'jpeg',
      'webp',
      'gif',
      'avif',
      'heic',
      'bmp',
      'svg',
    ].includes(extension)
  )
    return 'image'
  if (['mp3', 'flac', 'wav', 'm4a', 'ogg', 'aac'].includes(extension))
    return 'audio'
  if (['mp4', 'webm', 'mov', 'm4v', 'mkv'].includes(extension)) return 'video'
  return 'file'
}

function filesIn(body: string, imports: Map<string, FileInfo>) {
  const files = new Map<string, FileInfo & { extension: string }>()
  for (const [, alt, id, extension] of body.matchAll(attachment)) {
    if (files.has(id)) continue
    const info = imports.get(id)
    const kind = info?.kind ?? category(extension)
    const name = alt.replace(/\\([\\[\]])/g, '$1').trim()
    files.set(id, {
      id,
      kind,
      extension,
      size: info?.size,
      filename: name || info?.filename || `${labels[kind]} ${files.size + 1}`,
    })
    if (files.size === 50) break
  }
  return [...files.values()]
}

function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  const unit = Math.min(4, Math.floor(Math.log2(bytes) / 10))
  return `${Number((bytes / 1024 ** unit).toFixed(1))} ${['B', 'KiB', 'MiB', 'GiB', 'TiB'][unit]}`
}

export function Attachments({
  body,
  imports,
  open,
}: {
  body: string
  imports: Map<string, FileInfo>
  open?: () => void
}) {
  const files = useMemo(() => filesIn(body, imports), [body, imports])
  if (!files.length) return null
  return (
    <ul className="bb-files" aria-label="Attachments">
      {files.map(({ id, kind = 'file', filename, extension, size }) => (
        <li key={id}>
          <span className="bb-file-icon" aria-hidden="true">
            <Codicon name={icons[kind]} size={19} />
          </span>
          <div>
            <strong>
              <bdi>{filename}</bdi>
            </strong>
            <small>
              {labels[kind]} · {extension.toUpperCase()}
              {size !== undefined ? ` · ${fileSize(size)}` : ''}
            </small>
          </div>
          {open ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              title="View in BrainBro"
              aria-label={`Open note in BrainBro to view ${filename}`}
              onClick={open}
            >
              <Codicon name="link-external" size={16} />
            </Button>
          ) : null}
        </li>
      ))}
    </ul>
  )
}
