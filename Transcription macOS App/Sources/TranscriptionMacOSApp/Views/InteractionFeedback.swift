import SwiftUI

private struct InteractionFeedback<Value: Equatable>: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduced
    let value: Value

    func body(content: Content) -> some View {
        content.animation(reduced ? nil : .easeOut(duration: 0.16), value: value)
    }
}

extension View {
    func feedback<Value: Equatable>(for value: Value) -> some View {
        modifier(InteractionFeedback(value: value))
    }
}
