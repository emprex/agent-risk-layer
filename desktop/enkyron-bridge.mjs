#!/usr/bin/env node
// ENKYRON local IPC backend. No web server, browser, active tests or LLM authority.
// Executed by the native Qt client under the local operator OS account.
import crypto from 'node:crypto';
import os from 'node:os';
import pg from 'pg';
import {ticketFiles} from './enkyron-ticket-files.mjs';
import {listMailDocumentCandidates} from './enkyron-mail-document-candidates.mjs';
import {linkAttachmentToDossier as saveMailDossier, validateDossierLink as validateMailDossier} from './enkyron-mail-document-dossier-links.mjs';
import { resolveEnkyronDatabase, requireEnkyronUatCommand, requireEnkyronUatPayload, requireEnkyronUxPreviewCommand, verifyEnkyronUatDatabase } from './enkyron-uat-database.mjs';
import { boundedSearch, noteInput, requireTicketId, verifiedMaster, localWorkNoteOperator } from './enkyron-contract.mjs';
import {readWorkNoteDraft,saveWorkNoteDraft,validateWorkNoteDraft}
  from './enkyron-ticket-note-drafts.mjs';
import {archivedAssessmentReport} from './enkyron-final-report-reader.mjs';
import { readEvidenceRegister, validatedEvidenceRequest } from './enkyron-evidence-register.mjs';
import {readT05Queue,readT05Qualification,previewT05Qualification,recordT05Qualification,recordT05SharedScope,validateT05SharedScopeRecord,validateT05Identity,validateT05Review} from './enkyron-t05-qualification.mjs';
import { readKb001EvidenceIntegrity,validateKb001IntegrityRequest } from './enkyron-evidence-integrity.mjs';
import {replayTicketSourceEvidence} from './enkyron-batch-source-replay.mjs';
import {previewInitialMaster,recordInitialMaster} from './enkyron-master-initial.mjs';
import { listSalesProspects, listSalesProspectsPage, validateProspectPage } from './enkyron-crm-prospects.mjs';
import { listOpportunities, prospectOpportunity, createOpportunity, createCompanyOpportunity, createDirectCompanyOpportunity, correctCommercialOrigin, updateOpportunity, validateOpportunityCreate, validateCompanyOpportunityCreate, validateDirectCompanyOpportunityCreate, validateOriginCorrection, validateOpportunityUpdate } from './enkyron-crm-opportunities.mjs';
import { listActivityTimeline, recordActivity, validateActivity, requireOpportunityId } from './enkyron-crm-activities.mjs';
import { listMailDrafts, readMailDraft, createMailDraft, updateMailDraft, validateDraftCreate, validateDraftUpdate } from './enkyron-crm-mail-drafts.mjs';
import {suggestMailRecipients,recipientSearchTerm} from './enkyron-crm-mail-recipients.mjs';
import {prepareProspectOutreach,validateOutreachRequest} from './enkyron-crm-outreach.mjs';
import {recordManualSend,validateManualSend} from './enkyron-crm-mail-manual-sends.mjs';
import {mailAccess,mailStatus,mailThreads,mailMessages,mailEmailDetails,mailSent,mailScheduled,mailSendDraft,mailReplyDraft,mailThreadSendReview,validateMailReplyRequest,mailLinkSent,mailCheckProviderStatus,validateMailSendRequest,validateMailLinkRequest} from './enkyron-mail-service.mjs';
import {planThreadReply} from './enkyron-mail-thread-recipients.mjs';
import {reviewProfessionalSendDraft,validateProfessionalReviewRequest} from './enkyron-mail-professional-review.mjs';
import { getSalesOverview } from './enkyron-crm-overview.mjs';
import { getSalesPipeline, getSalesPipelinePage, validatePipelinePageRequest } from './enkyron-crm-pipeline.mjs';
import { getCompanyDossier } from './enkyron-crm-company-dossier.mjs';
import { getCompanyHistoryPage } from './enkyron-crm-company-history.mjs';
import { listCompanyFollowups, listUpcomingCompanyFollowups, createCompanyFollowup, updateCompanyFollowup, validateCompanyFollowupCreate, validateCompanyFollowupUpdate } from './enkyron-crm-company-followups.mjs';
import {reviewOutreachFollowup,validateOutreachFollowupRequest} from './enkyron-crm-outreach-followup.mjs';
import { recordQualificationReview, validateQualificationReview } from './enkyron-crm-qualification.mjs';
import { listProposalDrafts, readProposalDraft, createProposalDraft, updateProposalDraft, validateProposalCreate, validateProposalUpdate } from './enkyron-crm-proposals.mjs';
import { getCompanyProposalReadiness, validateCompanyProposalReadinessRequest } from './enkyron-crm-proposal-readiness.mjs';
import { createCompanyProposalDraft, validateCompanyProposalDraftCreate } from './enkyron-crm-company-proposal-create.mjs';
import { reviseCompanyProposalScope, readCompanyProposalContentVersions, validateCompanyProposalScopeRevision, parseCompanyProposalVersionsRequest } from './enkyron-crm-proposal-content-revisions.mjs';
import { readProposalLines, replaceProposalLines, validateProposalLines } from './enkyron-crm-proposal-lines.mjs';
import { readProposalForDraftPdf } from './enkyron-crm-proposal-export.mjs';
import { readSowSources } from './enkyron-crm-sow-sources.mjs';
import {readSowDraft,recordSowDraft,validateSowDraft} from './enkyron-crm-sow-drafts.mjs';
import {recordContractReference,validateContractReference} from './enkyron-crm-contract-references.mjs';
import {listServiceCatalog,readServiceCatalog,createServiceCatalog,updateServiceCatalog,validateServiceCatalog} from './enkyron-crm-service-catalog.mjs';
import { getTaxReviews, recordTaxReview, validateTaxReview } from './enkyron-crm-tax-review.mjs';
import {readCompanyProfile,recordCompanyProfile,validateCompanyProfile} from './enkyron-company-profile.mjs';
import {readPersonalProfile,recordPersonalProfile,validatePersonalProfile} from './enkyron-operator-personal-profile.mjs';
import {ownerMailAccessCard} from './enkyron-owner-mail-access.mjs';
import {explainLocalError} from './enkyron-db-errors.mjs';
import {explainMailOperationError} from './enkyron-mail-errors.mjs';
import {withMailExcerpts,runInboxRule,ruleHistory,localMailFolders,createLocalMailFolder,renameLocalMailFolder,deleteEmptyLocalMailFolder,localMailList,syncMailHeaders,
  localMailMessages,fetchAndCacheThread,syncLocalMailBodies,moveLocalThread,localMailLabels,
  createLocalLabel,labelLocalThread,flagLocalThread,setLocalThreadRead,
  localMailCompanyLink,linkLocalMailCompany} from './enkyron-mail-local.mjs';
import {listMailTicketLinks,listTicketMailLinks,linkMailTicket,validateMailTicketLink} from './enkyron-mail-ticket-links.mjs';
import {mergedMailConversation} from './enkyron-mail-conversation.mjs';
import {archiveNextMailBatch,mailArchiveStatus,readArchivedFullText,prepareMailReader} from './enkyron-mail-archive.mjs';
import {moveSavedMailRecord,listFiledSavedMail,clearTrashedLocalMail,validateRecordMove} from './enkyron-mail-record-filing.mjs';
import {listDossierDocuments,listAttachmentDossierLinks} from './enkyron-mail-document-dossier-links.mjs';
import {listAttachmentOptions,retrieveAttachmentToQuarantine,previewTextAttachment,previewBinaryAttachment} from './enkyron-mail-attachment-fetch.mjs';
import {calendarList,calendarCreate,calendarCreateTask,calendarCompleteTask,calendarReadTask,calendarUpdateTask}
  from './enkyron-calendar.mjs';
import {readBuyerReview,recordBuyerReview,validateBuyerReview} from './enkyron-crm-buyer-review.mjs';
import {readCommercialTerms,recordCommercialTerms,validateCommercialTerms} from './enkyron-crm-commercial-terms.mjs';
import {readInternalReview,recordInternalDecision,validateInternalDecision} from './enkyron-crm-internal-review.mjs';
import {readBillingPreparation,recordBillingWorksheet,validateBillingWorksheet} from './enkyron-crm-billing-worksheet.mjs';
import {readInvoicePreparation,recordInvoiceDraft,validateInvoiceDraft,listInvoiceDrafts,readInvoiceDraft} from './enkyron-crm-invoice-drafts.mjs';
import {readInvoiceIssueReview,recordInvoiceIssueReview,validateInvoiceIssueReview} from './enkyron-crm-invoice-issue-review.mjs';
import {readInvoiceIssuePreflight,issueInvoice,listIssuedInvoices,readIssuedInvoice,recordInvoicePayment,validateInvoiceIssue,validateInvoicePayment} from './enkyron-crm-invoice-issuance.mjs';
import {readQuoteIssuePreflight} from './enkyron-crm-quote-preflight.mjs';
import {readQuoteEvidenceReview,recordQuoteEvidenceReview,validateQuoteEvidenceReview} from './enkyron-crm-quote-evidence-review.mjs';
import {readQuoteExternalReport,recordQuoteExternalReport,validateQuoteExternalReport} from './enkyron-crm-quote-external-report.mjs';
import { listCompanyTickets, listLinkableTickets, ticketLinkedCompany, linkTicketToCompany, validateTicketLink, requireCompanyId } from './enkyron-crm-tickets.mjs';
import {listContactTickets,linkContactToTicket,validateContactTicketLink,requireContactId} from './enkyron-crm-contact-tickets.mjs';
import {assessmentPreflight,linkOrCreateTicketAssessment,readLinkedAssessmentContext} from './enkyron-ticket-assessment.mjs';
import {readTicketControlQueue,readTicketControlDetail,recordTicketControlApplicability,prepareTicketSourceReview} from './enkyron-ticket-controls.mjs';
import {closeCanonicalControlDatabase} from './enkyron-control-db-lifecycle.mjs';
import {prepareTicketApplicabilityBatch,recordTicketApplicabilityBatch} from './enkyron-control-batch.mjs';
import {prepareTicketControlDossiers,readPreparedTicketControlQueue,collectTicketStaticCandidates} from './enkyron-control-preparation.mjs';
import {recordKb001StaticEvidence,validateKb001EvidenceRecording} from './enkyron-static-evidence-handoff.mjs';
import {previewStaticMetadataBatch,recordStaticMetadataBatchChunk,validateStaticMetadataBatchCommit} from './enkyron-static-metadata-batch.mjs';
import {recordPilotLabHandoff,validatePilotLabHandoff} from './enkyron-pilot-lab-handoff.mjs';
import {revokeTicketAssociation,validateTicketRevocation,listTicketRevocations} from './enkyron-crm-ticket-corrections.mjs';
import {listReassignmentCandidates,reassignTicket,validateTicketReassignment,validateReassignmentLookup} from './enkyron-crm-ticket-reassignments.mjs';
import {listPrivacyRequests,recordPrivacyRequest,validatePrivacyIntake} from './enkyron-crm-privacy.mjs';
import {listRetentionReviews,recordRetentionReview,validateRetentionReview} from './enkyron-crm-retention.mjs';
import {readCompanyCsv} from './enkyron-crm-csv.mjs';
import {beginCsvExport,finishCsvExport,listCsvExportEvents,validateExportStart,validateExportFinish} from './enkyron-crm-csv-export-audit.mjs';
import {inspectCsvImport,commitCsvImport,validateCsvPreview,validateCsvCommit} from './enkyron-crm-csv-import.mjs';
import { previewProspectLink, associateProspect, validateProspectLink, requireProspectId } from './enkyron-crm-link.mjs';
import { listCompanies, listContacts, createCompany, createContact, validateCompany, validateContact } from './enkyron-crm.mjs';
import {readMissionBoard,createMissionPlan} from './enkyron-psa-missions.mjs';
import {createMissionWorkItem,completeMissionWorkItem,updateMissionWorkItem}
  from './enkyron-psa-work-items.mjs';
import {createMissionTimeEntry} from './enkyron-psa-time.mjs';
import {previewCompanyDuplicates,previewContactDuplicates} from './enkyron-crm-duplicates.mjs';
import {updateCompany,updateContact,validateCompanyEdit,validateContactEdit,listRecordChanges} from './enkyron-crm-edit.mjs';
import {listTicketActions,recordTicketAction,validateTicketAction} from './enkyron-ticket-actions.mjs';
import {readDeskDuplicateLink,recordDeskDuplicateLink,closeDeskLinkedDuplicate,
  validateDuplicateLinkRequest,validateDuplicateClosureRequest} from './enkyron-ticket-duplicates.mjs';
import {readTicketScopeReview,recordTicketScopeReview} from './enkyron-ticket-scope-review.mjs';
import {recordTicketTriage,readTicketTriage,validateTicketTriage}
  from './enkyron-ticket-triage.mjs';
import {
  createDeskTicket, updateDeskTicketStatus, validateIntake, validateStatusChange,
  listDeskTickets,validateDeskQueueFilter,
  assignDeskTicket, archiveDeskTicket, restoreDeskTicket, validateAssignment, validateArchive, validateRestore,
  readTicketWorkflow
} from './enkyron-ticket-intake.mjs';

// PSA planning uses the same Debian peer-authenticated operator as the CRM.
// There is no second Owner MFA dialog and NO remote login/HTTP endpoint.
const PSA_LOCAL_WRITES = new Set([
  'psa-create-mission', 'psa-add-work-item',
  'psa-update-work-item', 'psa-complete-work-item', 'psa-log-time'
]);
const socket = '/var/run/postgresql';
const config = {
  host: socket, port: 5432, user: os.userInfo().username,
  connectionTimeoutMillis: 5000, max: 1
};

function emit(payload) {
  process.stdout.write(JSON.stringify(payload) + '\n');
}

async function stdinJson(maxBytes=16000) {
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > maxBytes) throw new Error('Request exceeds size limit');
    chunks.push(chunk);
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')); }
  catch { throw new Error('Malformed note request'); }
}

async function ticketDetails(pool, id) {
  const ticketId = requireTicketId(id);
  const ticket = (await pool.query('SELECT * FROM arl_workbench_tickets WHERE id=$1', [ticketId])).rows[0];
  if (!ticket) throw new Error('Ticket not found');
  const notes = (await pool.query(
    `SELECT id,body,entered_by,created_at,source_type,source_id,source_revision
     FROM arl_workbench_notes WHERE ticket_id=$1
     ORDER BY created_at DESC,id DESC LIMIT 200`, [ticketId]
  )).rows;
  // ENKYRON_CANONICAL_APPLICABILITY_WORKNOTES_V1
  // Existing human applicability decisions are displayed as READ-ONLY virtual
  // Work Notes. We do not insert into arl_workbench_notes or alter the journal.
  // The existing ticket/snapshot/project binding is checked on the server.
  const canonicalDecisionRows = (await pool.query(`
    SELECT DISTINCT ON (r.entry_id)
           r.id AS revision_id, r.entry_id, r.decision, r.reason,
           r.evaluated_at, r.evaluation_digest, k.title AS control_title,
           s.id AS snapshot_id,
           s.assessment_configuration_json::jsonb #>> '{targetBinding,revision}'
             AS target_sha
    FROM control_applicability_revisions r
    JOIN arl_workbench_tickets t ON t.id=$1 AND t.linked_project_id=r.project_id
    JOIN security_projects p ON p.id=t.linked_project_id
      AND p.agent_assessment_id=t.linked_assessment_id
    JOIN system_snapshots s ON s.id=r.system_snapshot_id
      AND s.project_id=p.id AND s.status='current'
    JOIN control_snapshot_evaluations c ON c.id=r.evaluation_id
      AND c.entry_id=r.entry_id AND c.system_snapshot_id=s.id
    JOIN risk_knowledge_entries k ON k.id=r.entry_id
    WHERE (s.assessment_configuration_json::jsonb
       #>> '{assessmentBinding,assessmentId}')=t.linked_assessment_id
    ORDER BY r.entry_id,r.evaluated_at DESC,r.id DESC
  `,[ticketId])).rows;
  for (const r of canonicalDecisionRows) {
    notes.push({
      id: r.revision_id,
      body: [
        `CANONICAL HUMAN APPLICABILITY REVIEW — ${r.entry_id}`,
        r.control_title || '',
        `Recorded decision: ${r.decision}`,
        `Original decision date: ${r.evaluated_at}`,
        `Canonical revision ID: ${r.revision_id}`,
        `Canonical digest: ${r.evaluation_digest}`,
        `Snapshot: ${r.snapshot_id}`,
        `Frozen target revision: ${r.target_sha || 'not recorded'}`,
        '',
        'ORIGINAL HUMAN JUSTIFICATION (verbatim):',
        r.reason || '',
        '',
        'Read-only presentation of an existing canonical decision. '
          + 'Not a new Work Note, not evidence acceptance, not a test, '
          + 'and not a PASS/FAIL verdict.'
      ].join('\n'),
      entered_by: 'Existing canonical human review (read-only)',
      created_at: r.evaluated_at,
      source_type: 'canonical_applicability_view',
      source_id: r.entry_id,
      source_revision: r.target_sha
    });
  }
  // Date-order the combined view. Original Work Notes remain unchanged.
  notes.sort((a, b) =>
    new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    || String(b.id).localeCompare(String(a.id)));
  // END_ENKYRON_CANONICAL_APPLICABILITY_WORKNOTES_V1
  const events = (await pool.query(
    `SELECT id,event_type,detail,actor,created_at
     FROM arl_workbench_ticket_events WHERE ticket_id=$1
     ORDER BY created_at DESC,id DESC LIMIT 100`, [ticketId]
  )).rows;
  const triage=await readTicketTriage(pool,ticketId);
  const workflow=await readTicketWorkflow(pool,ticket);
  let noteDraft={available:false,draft:null};
  try {
    const saved=await readWorkNoteDraft(pool,ticketId,os.userInfo().username);
    noteDraft={available:true,draft:saved.draft};
  } catch(error) {
    if(error?.code!=='42P01')throw error;
    // Deployment has not yet applied migration 128. Existing note reads
    // still work; the operator is explicitly told autosave is unavailable.
  }
  return {ticket,notes,events,triage,
    local_operator:os.userInfo().username,
    allowed_statuses:workflow.allowed_statuses,
    workflow_profile:workflow.profile,
    closure_note_id:workflow.closure_note_id,
    note_draft:noteDraft};
}

async function masterDetails(pool, ticketId) {
  const { ticket } = await ticketDetails(pool, ticketId);
  if (!ticket.linked_project_id || !ticket.linked_assessment_id) {
    return { available: false, reason: 'Ticket has no linked canonical ARL assessment' };
  }
  const project = (await pool.query(
    `SELECT p.id,p.agent_assessment_id
     FROM security_projects p
     JOIN users u ON u.id=p.created_by
     WHERE p.id=$1 AND u.email LIKE '%@local.invalid'`, [ticket.linked_project_id]
  )).rows[0];
  if (!project || project.agent_assessment_id !== ticket.linked_assessment_id) {
    throw new Error('Local assessment binding is not valid');
  }
  const master = (await pool.query(
    `SELECT m.dossier_key,m.revision,m.recorded_at,m.record_type,
            m.project_id,m.assessment_id,m.system_snapshot_id,m.target_sha,
            m.document_md,m.document_sha256,
            s.project_id AS snapshot_project_id,
            s.status AS snapshot_status,s.version_identifier AS snapshot_version,
            s.assessment_configuration_json
     FROM assessment_master_dossier_revisions m
     JOIN system_snapshots s ON s.id=m.system_snapshot_id
     WHERE m.project_id=$1 AND m.assessment_id=$2
     ORDER BY m.revision DESC,m.recorded_at DESC LIMIT 1`,
    [ticket.linked_project_id, ticket.linked_assessment_id]
  )).rows[0];
  if (!master) return { available: false, reason: 'No recorded master dossier' };
  const check = verifiedMaster(master, ticket.linked_project_id, ticket.linked_assessment_id);
  return {
    available: true, project_id: ticket.linked_project_id,
    assessment_id: ticket.linked_assessment_id,
    dossier_key: master.dossier_key, revision: master.revision,
    recorded_at: master.recorded_at, snapshot_id: master.system_snapshot_id,
    snapshot_version: master.snapshot_version, snapshot_status: master.snapshot_status,
    target_sha: master.target_sha, document_md: master.document_md,
    document_sha256: check.digest, integrity: check.integrity,
    notice: 'Historical workpaper, not a new security verdict'
  };
}


async function saveNote(pool, payload) {
  const { ticketId, body } = noteInput(payload);
  const operator = localWorkNoteOperator(os.userInfo().username);
  const client = await pool.connect();
  try {
    await client.query('BEGIN');
    const ticket = (await client.query(
      'SELECT status,archived_at FROM arl_workbench_tickets WHERE id=$1 FOR UPDATE',
      [ticketId]
    )).rows[0];
    if (!ticket) throw new Error('Ticket not found');
    if (ticket.archived_at) throw new Error('Archived ticket is read-only');
    if (ticket.status === 'closed') throw new Error('Reopen closed ticket before adding notes');
    const id = crypto.randomUUID();
    await client.query(
      `INSERT INTO arl_workbench_notes
       (id,ticket_id,body,source_type,entered_by)
       VALUES($1,$2,$3,'manual',$4)`,
      [id, ticketId, body, operator]
    );
    await client.query(
      `INSERT INTO arl_workbench_ticket_events
       (id,ticket_id,event_type,detail,actor)
       VALUES($1,$2,'note_added','Manual work note',$3)`,
      [crypto.randomUUID(), ticketId, operator]
    );
    await client.query('UPDATE arl_workbench_tickets SET updated_at=NOW() WHERE id=$1', [ticketId]);
    // Drafts are not historical notes. Clear only this operator's draft,
    // within the same transaction as the official Work Note and its event.
    // Older deployments without migration 128 retain normal note saving.
    await client.query('SAVEPOINT work_note_draft_cleanup');
    try {
      await client.query(
        'DELETE FROM enkyron_ticket_note_drafts WHERE ticket_id=$1 AND operator=$2',
        [ticketId,operator]
      );
      await client.query('RELEASE SAVEPOINT work_note_draft_cleanup');
    } catch(error) {
      if(error?.code!=='42P01')throw error;
      // A missing draft migration must not abort the manual Work Note transaction.
      await client.query('ROLLBACK TO SAVEPOINT work_note_draft_cleanup');
      await client.query('RELEASE SAVEPOINT work_note_draft_cleanup');
    }
    await client.query('COMMIT');
    return { saved: true, id };
  } catch (error) {
    await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally { client.release(); }
}

async function evidenceRegister(pool, request) {
  // The master lookup and evidence index share one immutable PostgreSQL
  // snapshot, so a concurrent revision cannot mix different assessments.
  const client = await pool.connect();
  try {
    await client.query('BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');
    const result = await readEvidenceRegister(client, request, masterDetails);
    await client.query('COMMIT');
    return result;
  } catch (error) {
    await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally { client.release(); }
}

async function evidenceIntegrity(pool, request) {
  // The descriptor and Master must come from the same immutable DB view.
  // This operation never enables a writable connection or returns source data.
  const client=await pool.connect();
  try {
    await client.query('BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY');
    const result=await readKb001EvidenceIntegrity(client,request,masterDetails);
    await client.query('COMMIT');
    return result;
  } catch(error) {
    await client.query('ROLLBACK').catch(()=>{});
    throw error;
  } finally { client.release(); }
}

async function attachmentInput(){
  const chunks=[];
  let size=0;
  for await(const part of process.stdin){
    size+=part.length;
    if(size>14100000)throw Error('Request exceeds size limit');
    chunks.push(part);
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'));
}

async function main() {
  const command = process.argv[2];
  const fileCommand=['ticket-files-add','ticket-files-get','ticket-files-list','ticket-files-create'].includes(command);
  if (!fileCommand && !['tickets', 'ticket-list', 'tickets-archived', 'tickets-mine', 'tickets-mine-archived', 'ticket', 'ticket-note-draft-read', 'assessment-report-open', 'master', 'master-init-preview', 'master-init-record', 'note', 'evidence-register', 'evidence-integrity-read', 't05-queue', 't05-read', 't05-preview', 't05-record', 't05-shared-scope-record', 'create-ticket', 'ticket-status', 'ticket-assignment', 'ticket-archive', 'ticket-restore', 'ticket-note-draft-save', 'ticket-triage-save', 'ticket-actions', 'ticket-action-save', 'ticket-duplicate-links', 'ticket-duplicate-link-save', 'ticket-duplicate-close', 'ticket-scope-review', 'ticket-scope-save', 'assessment-preflight', 'assessment-link', 'assessment-context', 'control-queue', 'control-detail', 'control-batch-preview', 'control-batch-advice', 'control-batch-save', 'control-applicability-save', 'source-review', 'control-preparation', 'static-candidate-collect', 'batch-source-replay', 'static-batch-preview', 'static-batch-commit', 'pilot-lab-handoff', 'static-candidate-record', 'crm-prospects', 'crm-companies', 'psa-board', 'psa-create-mission', 'psa-add-work-item', 'psa-update-work-item', 'psa-complete-work-item', 'psa-log-time', 'crm-contacts', 'crm-company-duplicates', 'crm-contact-duplicates', 'crm-create-company', 'crm-create-contact', 'crm-edit-company', 'crm-edit-contact', 'crm-record-changes', 'crm-contact-tickets', 'crm-privacy-requests', 'crm-record-privacy-request', 'crm-retention-reviews', 'crm-record-retention-review', 'crm-link-contact-ticket', 'crm-prospect-review', 'crm-prospect-link', 'crm-prospects-page', 'crm-company-tickets', 'crm-ticket-revocations', 'crm-ticket-reassignment-options', 'crm-ticket-reassign', 'crm-revoke-ticket-link', 'crm-ticket-options', 'crm-ticket-company', 'crm-link-ticket', 'crm-opportunities', 'crm-prospect-opportunity', 'crm-create-opportunity', 'crm-company-opportunity-create', 'crm-company-direct-opportunity-create', 'crm-correct-commercial-origin', 'crm-update-opportunity', 'crm-activity-timeline', 'crm-record-activity', 'crm-prepare-outreach', 'crm-mail-drafts', 'mail-unsent-drafts', 'crm-mail-recipients', 'crm-mail-draft', 'crm-mail-create', 'crm-mail-update', 'crm-mail-manual-send', 'mail-status', 'mail-scheduled', 'mail-threads', 'mail-messages', 'mail-reply-preview', 'mail-thread-send-review', 'mail-sent', 'mail-professional-review', 'mail-send-draft', 'mail-reply-draft', 'mail-link-sent', 'mail-provider-status', 'mail-local-folders', 'mail-local-folder-create', 'mail-local-folder-rename', 'mail-local-folder-delete', 'mail-local-flag', 'mail-local-list', 'mail-local-company', 'mail-local-company-link', 'mail-local-ticket-links', 'mail-document-list', 'mail-document-links', 'mail-local-ticket-link', 'mail-ticket-conversations', 'mail-local-sync', 'mail-local-sync-bodies', 'mail-local-archive-sync', 'mail-archive-status','mail-attachment-options','mail-attachment-quarantine','mail-attachment-preview','mail-attachment-binary', 'mail-local-full-text', 'mail-local-messages','mail-thread-conversation', 'mail-local-fetch', 'mail-rule-apply','mail-rule-preview','mail-rule-history','mail-local-move', 'mail-record-move', 'mail-filed-records', 'mail-trash-clear', 'mail-local-read', 'mail-local-labels', 'mail-local-label-create', 'mail-local-label-assign', 'calendar-list', 'calendar-create', 'calendar-task-create', 'calendar-task-complete', 'calendar-task-read', 'calendar-task-update', 'crm-sales-overview', 'crm-sales-pipeline', 'crm-sales-pipeline-page', 'crm-company-dossier', 'crm-company-followups', 'crm-company-followups-upcoming', 'crm-company-followup-create', 'crm-company-followup-update', 'crm-outreach-followup', 'crm-company-csv', 'crm-csv-export-history', 'crm-csv-export-start', 'crm-csv-export-finish', 'crm-csv-import-check', 'crm-csv-import-commit', 'crm-record-qualification', 'crm-proposals', 'crm-proposal', 'crm-proposal-create', 'crm-proposal-update', 'crm-proposal-lines', 'crm-proposal-lines-save', 'crm-proposal-export', 'crm-sow-sources', 'crm-sow-draft', 'crm-sow-draft-save', 'crm-contract-reference-save', 'crm-tax-reviews', 'crm-tax-record', 'crm-own-profile', 'crm-own-profile-save', 'operator-profile', 'operator-profile-save', 'crm-buyer-review', 'crm-buyer-record', 'crm-commercial-terms', 'crm-commercial-record', 'crm-internal-review', 'crm-internal-decision', 'crm-billing-preparation', 'crm-billing-record', 'crm-invoice-drafts', 'crm-invoice-draft', 'crm-invoice-prepare', 'crm-invoice-record', 'crm-invoice-issue-review', 'crm-invoice-issue-record', 'crm-invoice-issue-preflight', 'crm-invoice-issue', 'crm-invoices-issued', 'crm-invoice-issued', 'crm-invoice-payment-record', 'crm-quote-issue-preflight', 'crm-quote-evidence-review', 'crm-quote-evidence-record', 'crm-quote-external-report', 'crm-quote-external-record', 'crm-service-catalog-list', 'crm-service-catalog-read', 'crm-service-catalog-create', 'crm-service-catalog-update', 'crm-company-history', 'crm-company-proposal-readiness', 'crm-company-proposal-create', 'crm-company-proposal-versions', 'crm-company-proposal-revise', 'mail-document-link', 'mail-document-candidates'].includes(command)) {
    throw new Error('Unsupported desktop operation');
  }
  const arg = process.argv[3] || '';
  if (['tickets', 'tickets-archived', 'tickets-mine', 'tickets-mine-archived', 'crm-prospects', 'crm-companies', 'crm-ticket-options', 'crm-opportunities', 'crm-mail-drafts','mail-unsent-drafts','crm-service-catalog-list'].includes(command)) boundedSearch(arg);
  if (command === 'crm-mail-recipients') recipientSearchTerm(arg);
   if (command === 'mail-provider-status' && !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(arg)) throw new Error('Invalid submitted draft ID');
   if (command === 'crm-company-tickets') requireCompanyId(arg);
  if (command === 'crm-ticket-revocations') requireCompanyId(arg);
  if (command === 'crm-contact-tickets') requireContactId(arg);
  if (command === 'crm-privacy-requests') requireContactId(arg);
  if (command === 'crm-retention-reviews') requireContactId(arg);
  if (command === 'crm-record-changes' && !/^(company|contact):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(arg)) throw new Error('Invalid CRM record history request');
  if (command === 'crm-company-dossier') requireCompanyId(arg);
  if (command === 'crm-company-proposal-readiness') validateCompanyProposalReadinessRequest(arg);
  if (command === 'crm-company-proposal-versions') parseCompanyProposalVersionsRequest(arg);
  if (command === 'crm-company-followups') requireCompanyId(arg);
  if (command === 'crm-company-csv') requireCompanyId(arg);
  if (command === 'crm-csv-export-history') requireCompanyId(arg);
  if (['crm-proposal','crm-proposal-lines','crm-proposal-export','crm-sow-sources','crm-sow-draft','crm-tax-reviews','crm-buyer-review','crm-commercial-terms','crm-internal-review','crm-billing-preparation','crm-invoice-draft','crm-invoice-prepare','crm-invoice-issue-review','crm-invoice-issue-preflight','crm-invoice-issued','crm-quote-issue-preflight','crm-quote-evidence-review','crm-quote-external-report','crm-service-catalog-read'].includes(command) && !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(arg)) throw new Error('Invalid CRM proposal ID');
  if (command === 'crm-ticket-company') requireTicketId(arg);
  if (['ticket', 'ticket-note-draft-read', 'assessment-report-open', 'master', 'master-init-preview', 'ticket-actions', 'ticket-scope-review', 'assessment-context', 't05-queue', 'control-queue', 'source-review', 'control-preparation', 'static-candidate-collect', 'batch-source-replay', 'static-batch-preview'].includes(command)) requireTicketId(arg);
  if (command === 'crm-prospect-review') requireProspectId(arg);
  if (command === 'crm-prospect-opportunity') requireProspectId(arg);
  if (command === 'crm-activity-timeline') requireOpportunityId(arg);
  if (command === 'crm-mail-draft' && !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(arg)) throw new Error('Invalid CRM draft ID');
  const payload = fileCommand ? await attachmentInput() : ['ticket-list', 'note', 'evidence-register', 'evidence-integrity-read', 't05-read', 't05-preview', 't05-record', 't05-shared-scope-record', 'create-ticket', 'ticket-status', 'ticket-assignment', 'ticket-archive', 'ticket-restore', 'ticket-note-draft-save', 'ticket-triage-save', 'ticket-action-save', 'ticket-duplicate-link-save', 'ticket-duplicate-close', 'ticket-scope-save', 'assessment-preflight', 'assessment-link', 'control-detail', 'control-batch-preview', 'control-batch-advice', 'control-batch-save', 'control-applicability-save', 'static-candidate-record', 'static-batch-commit', 'pilot-lab-handoff', 'master-init-record', 'crm-company-opportunity-create', 'crm-company-direct-opportunity-create', 'crm-correct-commercial-origin', 'psa-create-mission', 'psa-add-work-item', 'psa-update-work-item', 'psa-complete-work-item', 'psa-log-time', 'crm-create-company', 'crm-create-contact', 'crm-company-duplicates', 'crm-contact-duplicates', 'crm-edit-company', 'crm-edit-contact', 'crm-prospect-link', 'crm-prospects-page', 'crm-sales-pipeline-page', 'crm-link-ticket', 'crm-revoke-ticket-link', 'crm-ticket-reassignment-options', 'crm-ticket-reassign', 'crm-link-contact-ticket', 'crm-record-privacy-request', 'crm-record-retention-review', 'crm-csv-export-start', 'crm-csv-export-finish', 'crm-csv-import-check', 'crm-csv-import-commit', 'crm-create-opportunity', 'crm-update-opportunity', 'crm-record-activity', 'crm-company-followup-create', 'crm-company-followup-update', 'crm-outreach-followup', 'crm-prepare-outreach', 'crm-mail-create', 'crm-mail-update', 'crm-mail-manual-send', 'mail-scheduled', 'mail-threads', 'mail-messages', 'mail-reply-preview', 'mail-thread-send-review', 'mail-professional-review', 'mail-send-draft', 'mail-reply-draft', 'mail-link-sent', 'mail-local-folder-create', 'mail-local-folder-rename', 'mail-local-folder-delete', 'mail-local-flag', 'mail-local-list', 'mail-local-company', 'mail-local-company-link', 'mail-local-ticket-links', 'mail-document-list', 'mail-document-links', 'mail-local-ticket-link', 'mail-ticket-conversations', 'mail-local-sync', 'mail-local-sync-bodies', 'mail-local-archive-sync', 'mail-archive-status','mail-attachment-options','mail-attachment-quarantine','mail-attachment-preview','mail-attachment-binary', 'mail-local-full-text', 'mail-local-messages','mail-thread-conversation', 'mail-local-fetch', 'mail-rule-apply','mail-rule-preview','mail-rule-history','mail-local-move', 'mail-record-move', 'mail-filed-records', 'mail-trash-clear', 'mail-local-read', 'mail-local-label-create', 'mail-local-label-assign', 'calendar-list', 'calendar-create', 'calendar-task-create', 'calendar-task-complete', 'calendar-task-read', 'calendar-task-update', 'crm-record-qualification', 'crm-proposal-create', 'crm-proposal-update', 'crm-proposal-lines-save', 'crm-sow-draft-save', 'crm-contract-reference-save', 'crm-tax-record', 'crm-own-profile-save', 'operator-profile-save', 'crm-buyer-record', 'crm-commercial-record', 'crm-internal-decision', 'crm-billing-record', 'crm-invoice-record', 'crm-invoice-issue-record', 'crm-invoice-issue', 'crm-invoice-payment-record', 'crm-quote-evidence-record', 'crm-quote-external-record', 'crm-service-catalog-create', 'crm-service-catalog-update', 'crm-company-history', 'crm-company-proposal-create', 'crm-company-proposal-revise', 'mail-document-link', 'mail-document-candidates'].includes(command) ? await stdinJson(['mail-professional-review','mail-send-draft','mail-thread-send-review','mail-reply-draft'].includes(command) ? 3200000 : ['crm-csv-import-check','crm-csv-import-commit'].includes(command) ? 350000 : ['mail-reply-preview','mail-thread-send-review','mail-reply-draft','control-batch-preview','control-batch-advice','control-batch-save'].includes(command) ? 50000 :
    ['mail-local-sync','mail-local-sync-bodies','mail-local-fetch'].includes(command) ? 32000 : 16000) : null;
  const ticketFilter=command==='ticket-list' ? validateDeskQueueFilter(payload) : null;
  if (command === 'note') noteInput(payload);
  if (command === 'ticket-note-draft-save') validateWorkNoteDraft(payload);
  if (command === 'evidence-register') validatedEvidenceRequest(payload);
  if (command === 'evidence-integrity-read') validateKb001IntegrityRequest(payload);
  if (command === 't05-read') validateT05Identity(payload);
  if (command === 't05-preview') validateT05Review(payload);
  if (command === 't05-record') validateT05Review(payload,{commit:true});
  if (command === 't05-shared-scope-record') validateT05SharedScopeRecord(payload);
  if (command === 'static-candidate-record') validateKb001EvidenceRecording(payload);
  if (command === 'static-batch-commit') validateStaticMetadataBatchCommit(payload);
   if (command === 'pilot-lab-handoff') validatePilotLabHandoff(payload);
  if (command === 'create-ticket') validateIntake(payload);
  if (command === 'ticket-status') validateStatusChange(payload);
  if (command === 'ticket-assignment') validateAssignment(payload);
  if (command === 'ticket-archive') validateArchive(payload);
  if (command === 'ticket-restore') validateRestore(payload);
  if (command === 'ticket-triage-save') validateTicketTriage(payload);
  if (command === 'ticket-action-save') validateTicketAction(payload);
  if (command === 'ticket-duplicate-link-save') validateDuplicateLinkRequest(payload);
  if (command === 'ticket-duplicate-close') validateDuplicateClosureRequest(payload);
  if (['crm-create-company','crm-company-duplicates'].includes(command)) validateCompany(payload);
  if (['crm-create-contact','crm-contact-duplicates'].includes(command)) validateContact(payload);
  if (command === 'crm-edit-company') validateCompanyEdit(payload);
  if (command === 'crm-edit-contact') validateContactEdit(payload);
  if (command === 'crm-prospect-link') validateProspectLink(payload);
  if (command === 'crm-prospects-page') validateProspectPage(payload);
  if (command === 'crm-sales-pipeline-page') validatePipelinePageRequest(payload);
  if (command === 'crm-link-ticket') validateTicketLink(payload);
  if (command === 'mail-local-ticket-link') validateMailTicketLink(payload);
  if (command === 'mail-document-link') validateMailDossier(payload);
  if (command === 'crm-revoke-ticket-link') validateTicketRevocation(payload);
  if (command === 'crm-ticket-reassignment-options') validateReassignmentLookup(payload);
  if (command === 'crm-ticket-reassign') validateTicketReassignment(payload);
  if (command === 'crm-link-contact-ticket') validateContactTicketLink(payload);
  if (command === 'crm-record-privacy-request') validatePrivacyIntake(payload);
  if (command === 'crm-record-retention-review') validateRetentionReview(payload);
  if (command === 'crm-csv-export-start') validateExportStart(payload);
  if (command === 'crm-csv-export-finish') validateExportFinish(payload);
  if (command === 'crm-csv-import-check') validateCsvPreview(payload);
  if (command === 'crm-csv-import-commit') validateCsvCommit(payload);
  if (command === 'crm-create-opportunity') validateOpportunityCreate(payload);
  if (command === 'crm-company-opportunity-create') validateCompanyOpportunityCreate(payload);
  if (command === 'crm-company-direct-opportunity-create') validateDirectCompanyOpportunityCreate(payload);
  if (command === 'crm-correct-commercial-origin') validateOriginCorrection(payload);
  if (command === 'crm-update-opportunity') validateOpportunityUpdate(payload);
  if (command === 'crm-record-activity') validateActivity(payload);
  if (command === 'crm-outreach-followup') validateOutreachFollowupRequest(payload);
  if (command === 'crm-company-followup-create') validateCompanyFollowupCreate(payload);
  if (command === 'crm-company-followup-update') validateCompanyFollowupUpdate(payload);
  if (command === 'crm-prepare-outreach') validateOutreachRequest(payload);
  if (command === 'crm-mail-create') validateDraftCreate(payload);
  if (command === 'crm-mail-update') validateDraftUpdate(payload);
  if (command === 'mail-record-move') validateRecordMove(payload);
  if (command === 'crm-mail-manual-send') validateManualSend(payload);
  if (command === 'mail-professional-review') validateProfessionalReviewRequest(payload);
   if (command === 'mail-send-draft') validateMailSendRequest(payload);
  if (command === 'mail-reply-draft') validateMailReplyRequest(payload);
   if (command === 'mail-link-sent') validateMailLinkRequest(payload);
  if (command === 'crm-record-qualification') validateQualificationReview(payload);
  if (command === 'crm-proposal-create') validateProposalCreate(payload);
  if (command === 'crm-company-proposal-create') validateCompanyProposalDraftCreate(payload);
  if (command === 'crm-company-proposal-revise') validateCompanyProposalScopeRevision(payload);
  if (command === 'crm-proposal-update') validateProposalUpdate(payload);
  if (command === 'crm-proposal-lines-save') validateProposalLines(payload);
  if (command === 'crm-sow-draft-save') validateSowDraft(payload);
  if (command === 'crm-contract-reference-save') validateContractReference(payload);
  if (command === 'crm-tax-record') validateTaxReview(payload);
  if (command === 'crm-own-profile-save') validateCompanyProfile(payload);
  if (command === 'operator-profile-save') validatePersonalProfile(payload);
  if (command === 'crm-buyer-record') validateBuyerReview(payload);
  if (command === 'crm-commercial-record') validateCommercialTerms(payload);
  if (command === 'crm-internal-decision') validateInternalDecision(payload);
  if (command === 'crm-billing-record') validateBillingWorksheet(payload);
  if (command === 'crm-invoice-record') validateInvoiceDraft(payload);
  if (command === 'crm-invoice-issue-record') validateInvoiceIssueReview(payload);
  if (command === 'crm-invoice-issue') validateInvoiceIssue(payload);
  if (command === 'crm-invoice-payment-record') validateInvoicePayment(payload);
  if (command === 'crm-quote-evidence-record') validateQuoteEvidenceReview(payload);
  if (command === 'crm-quote-external-record') validateQuoteExternalReport(payload);
  if (command === 'crm-service-catalog-create') validateServiceCatalog(payload);
  if (command === 'crm-service-catalog-update') validateServiceCatalog(payload, true);
  const readOnly = command==='mail-scheduled' ? payload?.action==='list' : fileCommand ? ['ticket-files-get','ticket-files-list'].includes(command) : command === 'crm-outreach-followup' ? payload.confirmed !== true : !['psa-create-mission', 'psa-add-work-item', 'psa-update-work-item', 'psa-complete-work-item', 'psa-log-time', 'mail-local-company-link', 'mail-local-ticket-link','mail-attachment-quarantine', 'note', 't05-record', 't05-shared-scope-record', 'create-ticket', 'ticket-status', 'ticket-assignment', 'ticket-archive', 'ticket-restore', 'ticket-note-draft-save', 'ticket-triage-save', 'ticket-action-save', 'ticket-duplicate-link-save', 'ticket-duplicate-close', 'ticket-scope-save', 'assessment-link', 'control-batch-save', 'control-applicability-save', 'static-candidate-record', 'static-batch-commit', 'pilot-lab-handoff', 'master-init-record', 'crm-company-opportunity-create', 'crm-company-direct-opportunity-create', 'crm-correct-commercial-origin', 'crm-create-company', 'crm-create-contact', 'crm-edit-company', 'crm-edit-contact', 'crm-prospect-link', 'crm-link-ticket', 'crm-revoke-ticket-link', 'crm-ticket-reassign', 'crm-link-contact-ticket', 'crm-record-privacy-request', 'crm-record-retention-review', 'crm-csv-export-start', 'crm-csv-export-finish', 'crm-csv-import-commit', 'crm-create-opportunity', 'crm-update-opportunity', 'crm-record-activity', 'crm-company-followup-create', 'crm-company-followup-update', 'crm-mail-create', 'crm-mail-update', 'crm-mail-manual-send', 'mail-send-draft', 'mail-reply-draft', 'mail-link-sent', 'mail-threads', 'mail-local-folder-create', 'mail-local-folder-rename', 'mail-local-folder-delete', 'mail-local-flag', 'mail-local-sync', 'mail-local-sync-bodies', 'mail-local-archive-sync', 'mail-local-fetch', 'mail-rule-apply','mail-local-move', 'mail-record-move', 'mail-trash-clear', 'mail-local-read', 'mail-local-label-create', 'mail-local-label-assign', 'calendar-create', 'calendar-task-create', 'calendar-task-complete', 'calendar-task-update', 'crm-record-qualification', 'crm-proposal-create', 'crm-proposal-update', 'crm-proposal-lines-save', 'crm-sow-draft-save', 'crm-contract-reference-save', 'crm-tax-record', 'crm-own-profile-save', 'operator-profile-save', 'crm-buyer-record', 'crm-commercial-record', 'crm-internal-decision', 'crm-billing-record', 'crm-invoice-record', 'crm-invoice-issue-record', 'crm-invoice-issue', 'crm-invoice-payment-record', 'crm-quote-evidence-record', 'crm-quote-external-record', 'crm-service-catalog-create', 'crm-service-catalog-update', 'crm-company-proposal-create', 'crm-company-proposal-revise', 'mail-document-link'].includes(command);
  const dbTarget = resolveEnkyronDatabase();
  if(command==='mail-scheduled'&&(dbTarget.uat||dbTarget.database!=='arl_local'||
     process.env.ENKYRON_UX_PREVIEW_READ_ONLY==='1'))throw Error('Scheduling unavailable in preview');
  if(fileCommand && (dbTarget.uat || dbTarget.database!=='arl_local' || process.env.ENKYRON_UX_PREVIEW_READ_ONLY==='1'))
    throw Error('Unsupported ticket attachment environment');
  requireEnkyronUatCommand(dbTarget, command);
  // UX preview refuses unknown/write actions before a DB connection exists.
  requireEnkyronUxPreviewCommand(dbTarget, command);
  requireEnkyronUatPayload(dbTarget, command, payload);
  const previewReadOnly = dbTarget.uat &&
    process.env.ENKYRON_UX_PREVIEW_READ_ONLY === '1';
  const pool = new pg.Pool({
    ...config,
    database: dbTarget.database,
    options: (readOnly || previewReadOnly)
      ? '-c default_transaction_read_only=on -c statement_timeout=8000'
      : '-c statement_timeout=8000 -c lock_timeout=3000'
  });
  let result;
  try {
    await verifyEnkyronUatDatabase(pool, dbTarget);
    if(command==='psa-board'||PSA_LOCAL_WRITES.has(command)){
      // Actual PostgreSQL peer identity, not a name supplied in UI or JSON.
      // Planning only. No scope to test agents, send mail or approve contracts.
      if(dbTarget.uat||dbTarget.database!=='arl_local')
        throw new Error('PSA local database identity mismatch');
      const identity=(await pool.query(
        "SELECT current_database() AS database,current_user AS actor,"
        +"current_setting('port') AS port"
      )).rows[0];
      if(identity?.database!=='arl_local'||
         identity?.actor!==os.userInfo().username||identity?.port!=='5432')
        throw new Error('PSA local database identity mismatch');
    }
    result =
      command === 'ticket-files-create' ? await createDeskTicket(pool,payload.ticket,os.userInfo().username,{files:payload.files}) :
      fileCommand ? await ticketFiles(pool,command,payload) :
      command === 'ticket-list' ? await listDeskTickets(
        pool,ticketFilter.search,os.userInfo().username,ticketFilter
      ) :
      command === 'tickets' ? await listDeskTickets(pool, arg, os.userInfo().username) :
      command === 'tickets-archived' ? await listDeskTickets(pool, arg, os.userInfo().username, {includeArchived:true}) :
      command === 'tickets-mine' ? await listDeskTickets(pool, arg, os.userInfo().username, {mineOnly:true}) :
      command === 'tickets-mine-archived' ? await listDeskTickets(pool, arg, os.userInfo().username, {mineOnly:true,includeArchived:true}) :
      command === 'crm-prospects' ? await listSalesProspects(pool, arg, os.userInfo().username) :
      command === 'crm-prospects-page' ? await listSalesProspectsPage(pool, payload, os.userInfo().username) :
      command === 'crm-companies' ? await listCompanies(pool, arg, os.userInfo().username) :
      command === 'psa-board' ? await readMissionBoard(pool, os.userInfo().username) :
      command === 'psa-create-mission' ? await createMissionPlan(pool, payload, os.userInfo().username) :
      command === 'psa-add-work-item' ? await createMissionWorkItem(pool, payload, os.userInfo().username) :
      command === 'psa-update-work-item' ? await updateMissionWorkItem(pool, payload, os.userInfo().username) :
      command === 'psa-complete-work-item' ? await completeMissionWorkItem(pool, payload, os.userInfo().username) :
      command === 'psa-log-time' ? await createMissionTimeEntry(pool, payload, os.userInfo().username) :
      command === 'crm-company-duplicates' ? await previewCompanyDuplicates(pool, payload, os.userInfo().username) :
      command === 'crm-contact-duplicates' ? await previewContactDuplicates(pool, payload, os.userInfo().username) :
      command === 'crm-contacts' ? await listContacts(pool, arg, os.userInfo().username) :
      command === 'crm-company-tickets' ? await listCompanyTickets(pool, arg, os.userInfo().username) :
      command === 'crm-ticket-revocations' ? await listTicketRevocations(pool, arg, os.userInfo().username) :
      command === 'crm-ticket-reassignment-options' ? await listReassignmentCandidates(pool, payload.destination_company_id, payload.search, os.userInfo().username) :
      command === 'crm-contact-tickets' ? await listContactTickets(pool, arg, os.userInfo().username) :
      command === 'crm-privacy-requests' ? await listPrivacyRequests(pool, arg, os.userInfo().username) :
      command === 'crm-retention-reviews' ? await listRetentionReviews(pool, arg, os.userInfo().username) :
      command === 'crm-company-dossier' ? await getCompanyDossier(pool, arg, os.userInfo().username) :
      command === 'crm-company-history' ? await getCompanyHistoryPage(pool, payload, os.userInfo().username) :
      command === 'crm-company-followups' ? await listCompanyFollowups(pool, arg, os.userInfo().username) :
      command === 'crm-company-followups-upcoming' ? await listUpcomingCompanyFollowups(pool, os.userInfo().username) :
      command === 'crm-outreach-followup' ? await reviewOutreachFollowup(pool, payload, os.userInfo().username) :
      command === 'crm-company-followup-create' ? await createCompanyFollowup(pool, payload, os.userInfo().username) :
      command === 'crm-company-followup-update' ? await updateCompanyFollowup(pool, payload, os.userInfo().username) :
      command === 'crm-company-csv' ? await readCompanyCsv(pool, arg, os.userInfo().username) :
      command === 'crm-csv-export-history' ? await listCsvExportEvents(pool, arg, os.userInfo().username) :
      command === 'crm-csv-export-start' ? await beginCsvExport(pool, payload, os.userInfo().username) :
      command === 'crm-csv-export-finish' ? await finishCsvExport(pool, payload, os.userInfo().username) :
      command === 'crm-csv-import-check' ? await inspectCsvImport(pool, payload, os.userInfo().username) :
      command === 'crm-csv-import-commit' ? await commitCsvImport(pool, payload, os.userInfo().username) :
      command === 'crm-record-qualification' ? await recordQualificationReview(pool, payload, os.userInfo().username) :
      command === 'crm-company-proposal-readiness' ? await getCompanyProposalReadiness(pool, arg, os.userInfo().username) :
      command === 'crm-proposals' ? await listProposalDrafts(pool, arg, os.userInfo().username) :
      command === 'crm-proposal' ? await readProposalDraft(pool, arg, os.userInfo().username) :
      command === 'crm-company-proposal-versions' ? await readCompanyProposalContentVersions(pool, parseCompanyProposalVersionsRequest(arg), os.userInfo().username) :
      command === 'crm-company-proposal-revise' ? await reviseCompanyProposalScope(pool, payload, os.userInfo().username) :
      command === 'crm-company-proposal-create' ? await createCompanyProposalDraft(pool, payload, os.userInfo().username) :
      command === 'crm-proposal-create' ? await createProposalDraft(pool, payload, os.userInfo().username) :
      command === 'crm-proposal-update' ? await updateProposalDraft(pool, payload, os.userInfo().username) :
      command === 'crm-proposal-lines' ? await readProposalLines(pool, arg, os.userInfo().username) :
      command === 'crm-proposal-lines-save' ? await replaceProposalLines(pool, payload, os.userInfo().username) :
      command === 'crm-proposal-export' ? await readProposalForDraftPdf(pool, arg, os.userInfo().username) :
       command === 'crm-sow-sources' ? await readSowSources(pool, arg, os.userInfo().username) :
       command === 'crm-sow-draft' ? await readSowDraft(pool, arg, os.userInfo().username) :
       command === 'crm-sow-draft-save' ? await recordSowDraft(pool, payload, os.userInfo().username) :
       command === 'crm-contract-reference-save' ? await recordContractReference(pool, payload, os.userInfo().username) :
      command === 'crm-tax-reviews' ? await getTaxReviews(pool, arg, os.userInfo().username) :
      command === 'crm-tax-record' ? await recordTaxReview(pool, payload, os.userInfo().username) :
      command === 'crm-own-profile' ? await readCompanyProfile(pool, os.userInfo().username) :
      command === 'crm-own-profile-save' ? await recordCompanyProfile(pool, payload, os.userInfo().username) :
      command === 'operator-profile' ? await (async()=>{
         const operator=os.userInfo().username;
         const personal=await readPersonalProfile(pool,operator);
         const grant=await mailAccess(pool,operator);
         const card=ownerMailAccessCard(personal.current||{});
         card.mailboxes=card.mailboxes.map(m=>{
           const scoped=grant.mailboxes.find(x=>x.key===m.key);
           return {...m,permissions:scoped
             ?[...(scoped.can_read?['read']:[]),...(scoped.can_send?['send','reply']:[])]
             :[]};
         });
         card.notice=grant.schema_ready
           ?'Mailbox permissions recorded in local PostgreSQL.'
           :'Mail permissions are not provisioned yet; account profile is display only.';
         return {...personal,owner_access:card};
       })() :
      command === 'operator-profile-save' ? await recordPersonalProfile(pool, payload, os.userInfo().username) :
      command === 'crm-buyer-review' ? await readBuyerReview(pool, arg, os.userInfo().username) :
      command === 'crm-buyer-record' ? await recordBuyerReview(pool, payload, os.userInfo().username) :
      command === 'crm-commercial-terms' ? await readCommercialTerms(pool, arg, os.userInfo().username) :
      command === 'crm-commercial-record' ? await recordCommercialTerms(pool, payload, os.userInfo().username) :
      command === 'crm-internal-review' ? await readInternalReview(pool, arg, os.userInfo().username) :
      command === 'crm-internal-decision' ? await recordInternalDecision(pool, payload, os.userInfo().username) :
      command === 'crm-billing-preparation' ? await readBillingPreparation(pool, arg, os.userInfo().username) :
      command === 'crm-billing-record' ? await recordBillingWorksheet(pool, payload, os.userInfo().username) :
      command === 'crm-invoice-drafts' ? await listInvoiceDrafts(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-draft' ? await readInvoiceDraft(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-prepare' ? await readInvoicePreparation(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-record' ? await recordInvoiceDraft(pool, payload, os.userInfo().username) :
      command === 'crm-quote-evidence-review' ? await readQuoteEvidenceReview(pool, arg, os.userInfo().username) :
      command === 'crm-quote-evidence-record' ? await recordQuoteEvidenceReview(pool, payload, os.userInfo().username) :
      command === 'crm-quote-external-report' ? await readQuoteExternalReport(pool, arg, os.userInfo().username) :
      command === 'crm-quote-external-record' ? await recordQuoteExternalReport(pool, payload, os.userInfo().username) :
      command === 'crm-service-catalog-list' ? await listServiceCatalog(pool, arg, os.userInfo().username) :
      command === 'crm-service-catalog-read' ? await readServiceCatalog(pool, arg, os.userInfo().username) :
      command === 'crm-service-catalog-create' ? await createServiceCatalog(pool, payload, os.userInfo().username) :
      command === 'crm-service-catalog-update' ? await updateServiceCatalog(pool, payload, os.userInfo().username) :
      command === 'crm-quote-issue-preflight' ? await readQuoteIssuePreflight(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-issue-review' ? await readInvoiceIssueReview(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-issue-record' ? await recordInvoiceIssueReview(pool, payload, os.userInfo().username) :
      command === 'crm-invoice-issue-preflight' ? await readInvoiceIssuePreflight(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-issue' ? await issueInvoice(pool, payload, os.userInfo().username) :
      command === 'crm-invoices-issued' ? await listIssuedInvoices(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-issued' ? await readIssuedInvoice(pool, arg, os.userInfo().username) :
      command === 'crm-invoice-payment-record' ? await recordInvoicePayment(pool, payload, os.userInfo().username) :
      command === 'crm-ticket-options' ? await listLinkableTickets(pool, arg, os.userInfo().username) :
      command === 'crm-ticket-company' ? await ticketLinkedCompany(pool, arg, os.userInfo().username) :
      command === 'crm-link-ticket' ? await linkTicketToCompany(pool, payload, os.userInfo().username) :
      command === 'crm-revoke-ticket-link' ? await revokeTicketAssociation(pool, payload, os.userInfo().username) :
      command === 'crm-ticket-reassign' ? await reassignTicket(pool, payload, os.userInfo().username) :
      command === 'crm-link-contact-ticket' ? await linkContactToTicket(pool, payload, os.userInfo().username) :
      command === 'crm-record-privacy-request' ? await recordPrivacyRequest(pool, payload, os.userInfo().username) :
      command === 'crm-record-retention-review' ? await recordRetentionReview(pool, payload, os.userInfo().username) :
      command === 'crm-opportunities' ? await listOpportunities(pool, arg, os.userInfo().username) :
      command === 'crm-prospect-opportunity' ? await prospectOpportunity(pool, arg, os.userInfo().username) :
      command === 'crm-create-opportunity' ? await createOpportunity(pool, payload, os.userInfo().username) :
      command === 'crm-company-opportunity-create' ? await createCompanyOpportunity(pool, payload, os.userInfo().username) :
      command === 'crm-company-direct-opportunity-create' ? await createDirectCompanyOpportunity(pool, payload, os.userInfo().username) :
      command === 'crm-correct-commercial-origin' ? await correctCommercialOrigin(pool, payload, os.userInfo().username) :
      command === 'crm-update-opportunity' ? await updateOpportunity(pool, payload, os.userInfo().username) :
      command === 'crm-activity-timeline' ? await listActivityTimeline(pool, arg, os.userInfo().username) :
      command === 'crm-record-activity' ? await recordActivity(pool, payload, os.userInfo().username) :
      command === 'crm-sales-overview' ? await getSalesOverview(pool, os.userInfo().username) :
      command === 'crm-sales-pipeline' ? await getSalesPipeline(pool, os.userInfo().username) :
      command === 'crm-sales-pipeline-page' ? await getSalesPipelinePage(pool, payload, os.userInfo().username) :
      command === 'crm-prepare-outreach' ? await prepareProspectOutreach(pool, payload, os.userInfo().username) :
      command === 'crm-mail-drafts' ? await listMailDrafts(pool, arg, os.userInfo().username) :
      command === 'mail-unsent-drafts' ? await listMailDrafts(pool, arg, os.userInfo().username,{unsentOnly:true}) :
       command === 'crm-mail-recipients' ? await suggestMailRecipients(pool, arg, os.userInfo().username) :
      command === 'crm-mail-draft' ? await readMailDraft(pool, arg, os.userInfo().username) :
      command === 'crm-mail-create' ? await createMailDraft(pool, payload, os.userInfo().username) :
      command === 'crm-mail-update' ? await updateMailDraft(pool, payload, os.userInfo().username) :
      command === 'crm-mail-manual-send' ? await recordManualSend(pool, payload, os.userInfo().username) :
      command === 'mail-status' ? await mailStatus(pool,os.userInfo().username) :
      command === 'mail-threads' ? await mailThreads(pool,os.userInfo().username,payload?.mailbox,payload?.folder??'inbox') :
      command === 'mail-local-folders' ? await localMailFolders(pool,os.userInfo().username) :
      command === 'mail-local-folder-create' ? await createLocalMailFolder(pool,os.userInfo().username,payload) :
      command === 'mail-local-folder-rename' ? await renameLocalMailFolder(pool,os.userInfo().username,payload) :
      command === 'mail-local-folder-delete' ? await deleteEmptyLocalMailFolder(pool,os.userInfo().username,payload) :
      command === 'mail-local-list' ? await localMailList(pool,os.userInfo().username,payload) :
      command === 'mail-local-company' ? await localMailCompanyLink(pool,os.userInfo().username,payload) :
      command === 'mail-local-company-link' ? await linkLocalMailCompany(pool,os.userInfo().username,payload) :
      command === 'mail-local-ticket-links' ? await listMailTicketLinks(pool,os.userInfo().username,payload) :
       command === 'mail-document-candidates' ? await listMailDocumentCandidates(pool,os.userInfo().username,payload) :
       command === 'mail-document-link' ? await saveMailDossier(pool,os.userInfo().username,payload) :
       command === 'mail-document-list' ? await listDossierDocuments(pool,os.userInfo().username,payload) :
       command === 'mail-document-links' ? await listAttachmentDossierLinks(pool,os.userInfo().username,payload) :
      command === 'mail-ticket-conversations' ? await listTicketMailLinks(pool,os.userInfo().username,payload) :
      command === 'mail-local-ticket-link' ? await linkMailTicket(pool,os.userInfo().username,payload) :
      command === 'mail-local-sync' ? await syncMailHeaders(pool,os.userInfo().username,payload) :
      command === 'mail-local-sync-bodies' ? await syncLocalMailBodies(pool,os.userInfo().username,payload) :
      command === 'mail-local-archive-sync' ? await archiveNextMailBatch(pool,os.userInfo().username,payload) :
      command === 'mail-archive-status' ? await mailArchiveStatus(pool,os.userInfo().username,payload) :
      command === 'mail-attachment-options' ? await listAttachmentOptions(pool,os.userInfo().username,payload) :
      command === 'mail-attachment-quarantine' ? await retrieveAttachmentToQuarantine(pool,os.userInfo().username,payload) :
      command === 'mail-attachment-preview' ? await previewTextAttachment(pool,os.userInfo().username,payload) :
      command === 'mail-attachment-binary' ? await previewBinaryAttachment(pool,os.userInfo().username,payload) :
      command === 'mail-local-full-text' ? await readArchivedFullText(pool,os.userInfo().username,payload) :
      command === 'mail-local-messages' ? await localMailMessages(pool,os.userInfo().username,payload) :
      command === 'mail-thread-conversation' ? await mergedMailConversation(pool,os.userInfo().username,payload) :
      command === 'mail-local-fetch' ? await fetchAndCacheThread(pool,os.userInfo().username,payload) :
      command === 'mail-rule-preview' ? await runInboxRule(pool,os.userInfo().username,payload) :
      command === 'mail-rule-apply' ? await runInboxRule(pool,os.userInfo().username,payload,true) :
      command === 'mail-rule-history' ? await ruleHistory(pool,os.userInfo().username,payload) :
      command === 'mail-local-move' ? await moveLocalThread(pool,os.userInfo().username,payload) :
      command === 'mail-record-move' ? await moveSavedMailRecord(pool,os.userInfo().username,payload) :
      command === 'mail-filed-records' ? await listFiledSavedMail(pool,os.userInfo().username,payload) :
      command === 'mail-trash-clear' ? await clearTrashedLocalMail(pool,os.userInfo().username,payload) :
      command === 'mail-local-labels' ? await localMailLabels(pool,os.userInfo().username) :
      command === 'mail-local-label-create' ? await createLocalLabel(pool,os.userInfo().username,payload) :
      command === 'mail-local-label-assign' ? await labelLocalThread(pool,os.userInfo().username,payload) :
      command === 'mail-local-flag' ? await flagLocalThread(pool,os.userInfo().username,payload) :
      command === 'mail-local-read' ? await setLocalThreadRead(pool,os.userInfo().username,payload) :
      command === 'calendar-list' ? await calendarList(pool,os.userInfo().username,payload) :
      command === 'calendar-create' ? await calendarCreate(pool,os.userInfo().username,payload) :
      command === 'calendar-task-create' ? await calendarCreateTask(pool,os.userInfo().username,payload) :
      command === 'calendar-task-complete' ? await calendarCompleteTask(pool,os.userInfo().username,payload) :
      command === 'calendar-task-read' ? await calendarReadTask(pool,os.userInfo().username,payload) :
      command === 'calendar-task-update' ? await calendarUpdateTask(pool,os.userInfo().username,payload) :
      command === 'mail-messages' ? await mailMessages(pool,os.userInfo().username,payload?.mailbox,payload?.thread_id) :
      command === 'mail-reply-preview' ? await (async()=>{
        if(!payload||!['direction','support'].includes(payload.mailbox))
          throw Error('M03 invalid mailbox for reply preview');
        // mailEmailDetails enforces mailbox read permission, exact IDs,
        // and Resend GET. No database write or outgoing request is made.
        const original=await mailEmailDetails(
          pool,os.userInfo().username,
          payload.mailbox,payload.thread_id,payload.email_id
        );
        return planThreadReply(original,{
          threadId:payload.thread_id,
          emailId:payload.email_id,
          replyAll:payload.reply_all,
          additionalCc:payload.additional_cc,
          additionalBcc:payload.additional_bcc,
          text:payload.text
        });
      })() :
      command === 'mail-thread-send-review' ? await mailThreadSendReview(pool,os.userInfo().username,payload) :
      command === 'mail-scheduled' ? await mailScheduled(pool,os.userInfo().username,payload) :
      command === 'mail-sent' ? await mailSent(pool,os.userInfo().username) :
      command === 'mail-professional-review' ? await reviewProfessionalSendDraft(pool,os.userInfo().username,payload) :
       command === 'mail-send-draft' ? await mailSendDraft(pool,os.userInfo().username,payload) :
      command === 'mail-reply-draft' ? await mailReplyDraft(pool,os.userInfo().username,payload) :
       command === 'mail-link-sent' ? await mailLinkSent(pool,os.userInfo().username,payload) :
       command === 'mail-provider-status' ? await mailCheckProviderStatus(pool,os.userInfo().username,arg) :
      command === 'crm-prospect-review' ? await previewProspectLink(pool, arg, os.userInfo().username) :
      command === 'crm-prospect-link' ? await associateProspect(pool, payload, os.userInfo().username) :
      command === 'crm-create-company' ? await createCompany(pool, payload, os.userInfo().username) :
      command === 'crm-create-contact' ? await createContact(pool, payload, os.userInfo().username) :
      command === 'crm-edit-company' ? await updateCompany(pool, payload, os.userInfo().username) :
      command === 'crm-edit-contact' ? await updateContact(pool, payload, os.userInfo().username) :
      command === 'crm-record-changes' ? await listRecordChanges(pool, arg.split(':',1)[0], arg.slice(arg.indexOf(':')+1), os.userInfo().username) :
      command === 'ticket' ? await ticketDetails(pool, arg) :
      command === 'assessment-report-open' ? await archivedAssessmentReport(pool,arg,os.userInfo().username) :
      command === 'ticket-actions' ? await listTicketActions(pool, arg) :
      command === 'ticket-duplicate-links' ? await readDeskDuplicateLink(pool, arg) :
      command === 'ticket-scope-review' ? await readTicketScopeReview(pool, arg, os.userInfo().username) :
      command === 'ticket-scope-save' ? await recordTicketScopeReview(pool, payload, os.userInfo().username) :
      command === 'assessment-preflight' ? await assessmentPreflight(pool, payload, os.userInfo().username) :
      command === 'assessment-link' ? await linkOrCreateTicketAssessment(pool, payload, os.userInfo().username) :
      command === 'assessment-context' ? await readLinkedAssessmentContext(pool, arg) :
      command === 'control-queue' ? await readPreparedTicketControlQueue(pool, arg) :
      command === 'source-review' ? await prepareTicketSourceReview(pool, arg) :
      command === 'control-preparation' ? await prepareTicketControlDossiers(pool, arg) :
      command === 'static-candidate-collect' ? await collectTicketStaticCandidates(pool, arg) :
      command === 'batch-source-replay' ? await replayTicketSourceEvidence(pool, arg, {masterReader:masterDetails}) :
      command === 'static-batch-preview' ? await previewStaticMetadataBatch(pool, arg) :
      command === 'static-batch-commit' ? await recordStaticMetadataBatchChunk(pool, payload, os.userInfo().username) :
      command === 'pilot-lab-handoff' ? await recordPilotLabHandoff(pool, payload, os.userInfo().username, {masterReader:masterDetails}) :
      command === 'static-candidate-record' ? await recordKb001StaticEvidence(pool, payload, os.userInfo().username) :
      command === 'control-batch-preview' ? await prepareTicketApplicabilityBatch(pool,payload,os.userInfo().username) :
      command === 'control-batch-advice' ? await prepareTicketApplicabilityBatch(pool,payload,os.userInfo().username,{advice:true}) :
      command === 'control-batch-save' ? await recordTicketApplicabilityBatch(pool,payload,os.userInfo().username) :
      command === 'control-detail' ? await readTicketControlDetail(pool, payload) :
      command === 'control-applicability-save' ? await recordTicketControlApplicability(pool, payload, os.userInfo().username) :
      command === 'master' ? await masterDetails(pool, arg) :
      command === 'master-init-preview' ? await previewInitialMaster(pool, arg, os.userInfo().username) :
      command === 'master-init-record' ? await recordInitialMaster(pool, payload, os.userInfo().username) :
      command === 'evidence-register' ? await evidenceRegister(pool, payload) :
       command === 't05-queue' ? await readT05Queue(pool, arg, masterDetails) :
       command === 't05-read' ? await readT05Qualification(pool, payload, masterDetails) :
       command === 't05-preview' ? await previewT05Qualification(pool, payload, masterDetails) :
       command === 't05-record' ? await recordT05Qualification(pool, payload, os.userInfo().username, masterDetails) :
       command === 't05-shared-scope-record' ? await recordT05SharedScope(pool, payload, os.userInfo().username, masterDetails) :
      command === 'evidence-integrity-read' ? await evidenceIntegrity(pool, payload) :
      command === 'create-ticket' ? await createDeskTicket(pool, payload, os.userInfo().username) :
      command === 'ticket-status' ? await updateDeskTicketStatus(pool, payload, os.userInfo().username) :
      command === 'ticket-assignment' ? await assignDeskTicket(pool, payload, os.userInfo().username) :
      command === 'ticket-archive' ? await archiveDeskTicket(pool, payload, os.userInfo().username) :
      command === 'ticket-restore' ? await restoreDeskTicket(pool, payload, os.userInfo().username) :
      command === 'ticket-note-draft-read' ? await readWorkNoteDraft(pool,arg,os.userInfo().username) :
      command === 'ticket-note-draft-save' ? await saveWorkNoteDraft(pool,payload,os.userInfo().username) :
      command === 'ticket-triage-save' ? await recordTicketTriage(pool, payload, os.userInfo().username) :
      command === 'ticket-action-save' ? await recordTicketAction(pool, payload, os.userInfo().username) :
      command === 'ticket-duplicate-link-save' ? await recordDeskDuplicateLink(pool, payload, os.userInfo().username) :
      command === 'ticket-duplicate-close' ? await closeDeskLinkedDuplicate(pool, payload, os.userInfo().username) :
      await saveNote(pool, payload);
    if (["mail-local-list","mail-unsent-drafts"].includes(command) ||
        (command === "mail-sent" && arg !== "history-only")) {
      result = await withMailExcerpts(pool,os.userInfo().username,command,result);
    }
    if (["mail-thread-conversation","mail-local-messages","mail-local-fetch"].includes(command)) {
      result = await prepareMailReader(pool,os.userInfo().username,result,
        command === 'mail-local-messages' && payload?.include_images === true);
    }
  } finally {
    // The Qt bridge delivers its response after subprocess exit. Release the
    // canonical ARL pool as well as the Desk pool on success and refusal.
    try { await closeCanonicalControlDatabase(); }
    finally { await pool.end(); }
  }
  emit({ ok: true, result });
}

main().catch(error => {
  const message = String(error?.message || '');
  // Duplicate workflow: expose only a bounded SQLSTATE and a safe, actionable
  // explanation. Never echo SQL, operands, credentials or DB detail.
  const duplicateOperation=['ticket-duplicate-link-save','ticket-duplicate-close']
    .includes(process.argv[2]);
  const duplicateSqlState=typeof error?.code==='string' &&
    /^[0-9A-Z]{5}$/.test(error.code)?error.code:'';
  const duplicateDbRefusals={
    '23505':'This duplicate is already linked. Refresh the ticket.',
    '23503':'The referenced ticket no longer exists. Refresh both tickets.',
    '23514':'The duplicate link violates a database validation rule. Review evidence fields.',
    '42501':'PostgreSQL operator permissions do not allow recording duplicate links.',
    '42P01':'Duplicate link schema 129 is unavailable. Verify the migration.',
    '42703':'Duplicate link schema differs from the expected migration. Review database schema.',
    '22P02':'A duplicate link identifier was rejected by PostgreSQL.',
    '40P01':'Concurrent update detected. Refresh the tickets and retry.',
    '40001':'A concurrent ticket change was detected. Refresh before linking.'
  };
  const duplicateSafeError=duplicateOperation && duplicateSqlState ?
    (duplicateDbRefusals[duplicateSqlState] ||
     'Duplicate operation could not be saved (SQLSTATE '+duplicateSqlState+
     '). Review the local database log without changing existing tickets.') : null;
  const expected =
    /^(Invalid |Search |Note |Request |Malformed |Ticket not found|Reopen closed|Unsupported |Local assessment|Control review|Master |No recorded|Verified assessment|Status transition|Reviewed ticket|Ticket completion|Ticket changed|Assign this ticket|title is|required|client is|request description is|Archived |Close ticket|Archive reason|Ticket already|Ticket is not archived|Only the local operator|Work Note draft|Closed or archived tickets|Ticket assignment|Ticket action|Duplicate link|Duplicate closure|Closed or archived|Only the assigned|Technical scope review|Static evidence review|Batch source replay|Batch metadata evidence|Pilot lab handoff|T05 source qualification|PSA |CRM |Calendar )/.test(message);
  const operation=process.argv[2];
  const profileOperation=['crm-own-profile','crm-own-profile-save'].includes(operation);
  const mailOperation=['mail-scheduled', 'mail-threads','mail-messages','mail-reply-preview','mail-thread-send-review','mail-status','mail-local-folders','mail-local-folder-create','mail-local-folder-rename','mail-local-folder-delete','mail-local-list','mail-local-company','mail-local-company-link','mail-local-ticket-links','mail-document-list','mail-document-links','mail-local-ticket-link','mail-ticket-conversations','mail-local-sync','mail-local-sync-bodies','mail-local-archive-sync','mail-archive-status','mail-attachment-options','mail-attachment-quarantine','mail-attachment-preview','mail-attachment-binary','mail-local-full-text','mail-local-messages','mail-thread-conversation','mail-local-fetch','mail-rule-apply','mail-rule-preview','mail-rule-history','mail-local-move','mail-local-labels','mail-local-label-create','mail-local-label-assign','mail-local-flag','mail-local-read','calendar-list','calendar-create','calendar-task-create','calendar-task-complete', 'mail-document-link', 'mail-document-candidates'].includes(operation);
  emit({ ok: false, error: profileOperation
    ? explainLocalError(error)
    : mailOperation ? explainMailOperationError(error)
    : expected ? message.slice(0, 250)
    : duplicateSafeError ||
      'Local PostgreSQL operation failed. Check database, permissions and migrations.' });
  process.exitCode = 1;
});
