import type { ReactElement } from 'react'
import { Icon } from '../../../components/Icon'
import type { GovernanceWalkthroughStage } from '../constants/content'

type GovernanceTimelineProps = {
  activeStageId?: string
  desktopPanelId: string
  inlinePanel?: ReactElement
  onStageSelect: (index: number) => void
  stages: GovernanceWalkthroughStage[]
}

export function GovernanceTimeline({
  activeStageId,
  desktopPanelId,
  inlinePanel,
  onStageSelect,
  stages,
}: GovernanceTimelineProps) {
  return (
    <ol aria-label="Governance walkthrough stages" className="governance-timeline">
      {stages.map((stage, index) => {
        const isActive = stage.id === activeStageId
        const inlinePanelId = `walkthrough-panel-${stage.id}`

        return (
          <li className="governance-timeline__item" key={stage.id}>
            <button
              aria-controls={inlinePanel ? inlinePanelId : desktopPanelId}
              aria-current={isActive ? 'step' : undefined}
              aria-expanded={inlinePanel ? isActive : undefined}
              className="governance-timeline__button"
              onClick={() => onStageSelect(index)}
              type="button"
            >
              <span className="governance-timeline__index">
                {String(index + 1).padStart(2, '0')}
              </span>
              <Icon
                className="governance-timeline__icon"
                icon={stage.icon}
                size="sm"
              />
              <span className="governance-timeline__label">{stage.title}</span>
            </button>
            {inlinePanel && (
              <div
                className="governance-timeline__panel"
                hidden={!isActive}
                id={inlinePanelId}
              >
                {isActive && inlinePanel}
              </div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
