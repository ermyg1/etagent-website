import type { ReactNode } from 'react'
import type { DecisionRecordData, HumanDecision } from '../types'

const outcomes: Record<HumanDecision, string> = {
  ACCEPTED: 'Recommendation accepted',
  AMENDED: 'Recommendation amended',
  REJECTED: 'Recommendation rejected',
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>
}

export function DecisionRecord({ record }: { record: DecisionRecordData | null }) {
  if (!record) {
    return (
      <div aria-live="polite" className="bank-lock">
        <h3>Decision Record locked</h3>
        <p>Complete every Human Review requirement before a temporary record can be created.</p>
      </div>
    )
  }

  const auditFields = [
    ['Record ID', record.record_id],
    ['Case version', record.case_version],
    ['Claim type and amount', [record.claim_type, record.claim_amount].join(' · ')],
    ['Payment references', record.payment_references],
    ['Claim received', record.claim_received_at],
    ['Case snapshot', record.case_snapshot_at],
    ['Review target', record.review_target_date],
    ['Final deadline', record.final_deadline],
    ['Stop-clock status', record.stop_clock_status],
    ['Stop-clock intervals', record.stop_clock_intervals],
    ['Evidence references', record.evidence_references],
    ['Missing evidence', record.missing_evidence],
    ['Contradictions', record.contradictions],
    ['Policy ID and version', [record.policy_id, record.policy_version].join(' · ')],
    ['Policy effective date', record.policy_effective_date],
    ['Customer circumstances', record.customer_circumstance_status],
    ['Recommendation rationale', record.recommendation_rationale],
    ['Reviewer confirmations', record.reviewer_confirmations],
    ['Unresolved risk acknowledgement', record.unresolved_risks],
    ['Recorded at', record.recorded_at],
    ['Blocked capabilities', record.blocked_capabilities],
  ] as const

  return (
    <>
      <div className="bank-recommendation bank-record-outcome">
        <h3>{outcomes[record.human_decision]}</h3>
        <p><strong>{record.execution_status}.</strong> No real payment or reimbursement decision was made.</p>
      </div>
      <dl className="bank-record">
        <Detail label="Recommendation">{record.advisory_recommendation}</Detail>
        {record.human_amendments && <Detail label="Reviewer’s amendment">{record.human_amendments}</Detail>}
        <Detail label="Reviewer’s reason">{record.human_rationale}</Detail>
        <Detail label="Case and reviewer">{record.case_id} · {record.reviewer_role}</Detail>
      </dl>
      <p className="bank-record-note">This is a fictional, read-only record. It clears on refresh.</p>
      <details className="bank-record-audit">
        <summary>View audit details</summary>
        <dl className="bank-record">
          {auditFields.map(([label, value]) => (
            <Detail key={label} label={label}>
              {typeof value === 'string' ? value : value.length ? value.join(', ') : 'None'}
            </Detail>
          ))}
        </dl>
        <h3>Policy checks before human review</h3>
        <p>These are snapshots from before the reviewer recorded a decision.</p>
        <ul className="bank-record-rules">
          {record.policy_rule_results.map((rule) => (
            <li key={rule.id}>
              <strong>{rule.title} · {rule.state}</strong> ({rule.id})
              <p>{rule.rationale}</p>
              <p>Basis: {rule.basis}{rule.question && <> · Open question: {rule.question}</>}</p>
            </li>
          ))}
        </ul>
      </details>
    </>
  )
}
