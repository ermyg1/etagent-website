import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { governanceWalkthroughStages } from '../constants/content'
import { GovernanceTimeline } from './GovernanceTimeline'
import { WalkthroughControls } from './WalkthroughControls'
import { WalkthroughEvidencePanel } from './WalkthroughEvidencePanel'
import { WalkthroughStageDetail } from './WalkthroughStageDetail'

// Match the breakpoint at which the walkthrough stops using a sidebar.
const inlineQuery = '(max-width: 1023px)'
const desktopPanelId = 'governance-walkthrough-detail'

function subscribeToLayout(onChange: () => void) {
  const query = window.matchMedia(inlineQuery)
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

function readInlineLayout() {
  return window.matchMedia(inlineQuery).matches
}

export function GovernanceWalkthrough() {
  const inline = useSyncExternalStore(subscribeToLayout, readInlineLayout)
  const [activeIndex, setActiveIndex] = useState(0)
  const [expanded, setExpanded] = useState(false)
  const walkthrough = useRef<HTMLDivElement>(null)
  const mobileNavigation = useRef<'stage' | 'controls' | null>(null)
  const activeStage = governanceWalkthroughStages[activeIndex]
  const stageCount = governanceWalkthroughStages.length

  function bringStageIntoView(source: 'stage' | 'controls') {
    const button = walkthrough.current?.querySelector<HTMLButtonElement>(
      '[aria-current="step"]',
    )
    const heading = walkthrough.current?.querySelector<HTMLHeadingElement>(
      '.walkthrough-stage-detail__title',
    )
    if (!button || !heading) return

    // Align every selected row in the same place on a small screen. Merely
    // checking that its heading is visible can leave the explanation below
    // the fold, especially when returning to the first stage.
    button.scrollIntoView({ block: 'start', behavior: 'instant' })

    // The accordion trigger remains the keyboard target unless its internal
    // Previous/Next button was replaced, in which case focus the new heading.
    if (source === 'controls') heading.focus({ preventScroll: true })
    else button.focus({ preventScroll: true })
  }

  useLayoutEffect(() => {
    const source = mobileNavigation.current
    mobileNavigation.current = null
    if (inline && source) bringStageIntoView(source)
  }, [activeIndex, expanded, inline])

  const selectStage = (index: number) => {
    if (inline) {
      if (expanded && index === activeIndex) {
        bringStageIntoView('stage')
        return
      }
      mobileNavigation.current = 'stage'
      setExpanded(true)
    }
    setActiveIndex(index)
  }

  const moveStage = (offset: number) => {
    const next = activeIndex + offset
    if (next < 0 || next >= stageCount) return
    if (inline) mobileNavigation.current = 'controls'
    setActiveIndex(next)
  }

  const content = (
    <div
      className="governance-walkthrough__content"
      id={inline ? undefined : desktopPanelId}
    >
      <WalkthroughStageDetail stage={activeStage} stageNumber={activeIndex + 1} />
      <WalkthroughEvidencePanel stage={activeStage} />
      <WalkthroughControls
        activeIndex={activeIndex}
        onNext={() => moveStage(1)}
        onPrevious={() => moveStage(-1)}
        stageCount={stageCount}
      />
    </div>
  )

  return (
    <div className="governance-walkthrough" ref={walkthrough}>
      <GovernanceTimeline
        activeStageId={!inline || expanded ? activeStage.id : undefined}
        desktopPanelId={desktopPanelId}
        inlinePanel={inline ? content : undefined}
        onStageSelect={selectStage}
        stages={governanceWalkthroughStages}
      />
      {!inline && content}
    </div>
  )
}
