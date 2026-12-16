/// A clarification edits a preview request. A confirmation or uncertain write
/// must never turn back into a new expense when a view is restored.
public struct ExpenseClarification: Equatable, Sendable {
    public let text: String
    public let question: String
    public let createdAt: String

    public init?(payload: CapturePayloadV1, response: CaptureResponseV1) {
        guard payload.route == .expense, !payload.context.dryRun,
              !payload.context.userConfirmation, payload.context.userCancellation != true,
              response.status == "needs_input", response.writeCommitted == false,
              response.confirmationToken == nil, response.confirmation == nil,
              OutboxDeliveryService.isSafe(response: response, for: payload),
              let prompt = response.question ?? response.displayMessage, !prompt.isEmpty else { return nil }
        text = payload.capture.text
        createdAt = payload.createdAt
        question = prompt
    }

    public static func latest(in items: [OutboxItem]) -> Self? {
        guard let item = items.last(where: { $0.payload.route == .expense }),
              item.status == .sent, !item.isRetrySuppressed,
              let response = item.lastResponse else { return nil }
        return Self(payload: item.payload, response: response)
    }

    /// Keep relative dates anchored to the first dictation. The amended text
    /// gets a new request ID. Signed, in-flight and retry payloads are immutable.
    public func amending(_ fresh: CapturePayloadV1) -> CapturePayloadV1 {
        guard fresh.route == .expense, fresh.context.requiresConfirmation,
              !fresh.context.userConfirmation, fresh.context.userCancellation != true else { return fresh }
        var updated = fresh
        updated.createdAt = createdAt
        return updated
    }
}
