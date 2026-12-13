# State machines

Intake goes from unseen to durably accepted. Replays with the same content recover the acknowledgement. Changed content under the same key conflicts. Corrections require a new identity and history.

Jobs start pending. A claim enters processing and advances a fence. Only the current, unexpired owner may complete, schedule a retry or escalate to manual review. A later claim invalidates the previous writer. Preserve inputs in every state.

Proposed operational transitions require explicit authorization and compare-and-set versions. Allocation goes from proposed to approved or rejected, then approved to executed or cancelled. Recheck stock and hazards before dispatch. Delivery observations await validation. Record rejection as history. Receipt issuance is independent of physical verification.
