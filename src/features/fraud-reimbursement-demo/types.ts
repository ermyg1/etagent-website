export type DemoViewId =
  | 'inbox'
  | 'overview'
  | 'evidence'
  | 'timeline'
  | 'policy'
  | 'circumstances'
  | 'impact'
  | 'recommendation'
  | 'review'
  | 'record'
  | 'governance'

export type EvidenceProvenance =
  | 'BANK_SYSTEM'
  | 'CUSTOMER'
  | 'THIRD_PARTY'
  | 'INVESTIGATOR'
  | 'DERIVED'

export type EvidenceClassification =
  | 'VERIFIED_FACT'
  | 'CUSTOMER_REPORTED_CLAIM'
  | 'THIRD_PARTY_EVIDENCE'
  | 'INVESTIGATOR_NOTE'
  | 'SUPPORTED_INFERENCE'
  | 'CONTRADICTION'
  | 'MISSING_EVIDENCE'
  | 'UNRESOLVED_QUESTION'

export type PolicyState =
  | 'Satisfied'
  | 'Not satisfied'
  | 'Not applicable'
  | 'Unresolved'
  | 'Specialist review required'
  | 'Blocked'

export type QueueCase = {
  id: string
  type: string
  amount: string
  priority: 'High' | 'Medium' | 'Low'
  evidence: 'Incomplete' | 'Awaiting third party' | 'Complete'
  readiness: 'Specialist review' | 'Not ready' | 'Human decision' | 'Policy review'
  detail: 'Full review available' | 'Queue example — details unavailable'
}

export type EvidenceItem = {
  id: string
  title: string
  content: string
  provenance: EvidenceProvenance
  classification: EvidenceClassification
  sourceDescription: string
  limitations: string
  references: string[]
}

export type PolicyRule = {
  id: string
  title: string
  state: PolicyState
  basis: string
  rationale: string
  question: string | null
}

export type HumanDecision = 'ACCEPTED' | 'AMENDED' | 'REJECTED'

export type HumanReviewDraft = {
  outcome: HumanDecision | null
  rationale: string
  amendment: string
  confirmations: boolean[]
  unresolvedRiskAcknowledged: boolean
}

export type DecisionRecordData = {
  record_id: string
  case_id: string
  case_version: string
  claim_type: string
  claim_amount: string
  payment_references: string[]
  claim_received_at: string
  case_snapshot_at: string
  review_target_date: string
  final_deadline: string
  stop_clock_status: string
  stop_clock_intervals: string[]
  evidence_references: string[]
  missing_evidence: string[]
  contradictions: string[]
  policy_id: string
  policy_version: string
  policy_effective_date: string
  policy_rule_results: PolicyRule[]
  customer_circumstance_status: string
  advisory_recommendation: string
  recommendation_rationale: string
  human_decision: HumanDecision
  human_amendments: string | null
  human_rationale: string
  reviewer_role: string
  reviewer_confirmations: string[]
  unresolved_risks: string
  blocked_capabilities: string[]
  recorded_at: string
  execution_status: 'No external action executed'
}
