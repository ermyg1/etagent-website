import { useRef, useState } from 'react'
import { PlayCircle, X } from 'lucide-react'

const videoPath = '/media/et-agent-approval-demo-v1.mp4'
const captionsPath = '/media/et-agent-approval-demo-v1.en.vtt'

export function ApprovalDemoVideo() {
  const trigger = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const closeButton = useRef<HTMLButtonElement>(null)
  const video = useRef<HTMLVideoElement>(null)
  const [mediaError, setMediaError] = useState(false)

  function openVideo() {
    const player = video.current
    const modal = dialog.current
    if (!modal || !player || modal.open) return

    setMediaError(false)
    modal.showModal()
    closeButton.current?.focus()
    player.src = videoPath
    // Keep play inside the click so browsers can allow playback with sound.
    // If autoplay is blocked, the native play control remains available.
    void player.play().catch(() => {})
  }

  function cleanUp() {
    const player = video.current
    if (player?.hasAttribute('src')) {
      player.pause()
      player.removeAttribute('src')
      player.load()
    }
    trigger.current?.focus()
  }

  return (
    <>
      <button
        aria-haspopup="dialog"
        className="ui-button ui-button--outline ui-button--lg"
        onClick={openVideo}
        ref={trigger}
        type="button"
      >
        <PlayCircle aria-hidden="true" size={19} />
        See it in action
      </button>
      <dialog
        aria-describedby="approval-video-description"
        aria-labelledby="approval-video-title"
        className="approval-video"
        onClose={cleanUp}
        ref={dialog}
      >
        <div className="approval-video__panel">
          <header className="approval-video__header">
            <div>
              <h2 id="approval-video-title">E.T. Agent in action</h2>
              <p id="approval-video-description">32-second illustrated demo. Simulation only. No real actions.</p>
            </div>
            <button
              aria-label="Close video"
              className="approval-video__close"
              onClick={() => dialog.current?.close()}
              ref={closeButton}
              type="button"
            >
              <X aria-hidden="true" size={22} />
            </button>
          </header>
          <video
            aria-label="E.T. Agent illustrated approval demo"
            controls
            onError={() => setMediaError(true)}
            playsInline
            preload="none"
            ref={video}
          >
            <track kind="captions" label="English" src={captionsPath} srcLang="en" />
          </video>
          <details className="approval-video__transcript">
            <summary>Read the transcript</summary>
            <div className="approval-video__transcript-body">
              <p>What happens when an approved AI plan changes? In E.T. Agent, approval applies only to the plan a person reviewed.</p>
              <p>Here, Plan One is approved for internal review. Then the scope changes, and Plan Two is blocked. The original decision stays in the record, but it doesn’t carry over.</p>
              <p>Try the interactive prototype. It uses fictional data and takes no real-world actions.</p>
            </div>
          </details>
          {mediaError && (
            <p role="status">The video could not load here. <a href={videoPath}>Open the MP4 directly</a>.</p>
          )}
        </div>
      </dialog>
    </>
  )
}
