# Personal Watch App — Apple applications

This folder contains the native iPhone and Apple Watch applications for Personal Watch App.

## Shape

```text
PersonalWatchApp/
├── project.yml                         # XcodeGen project definition
├── Packages/PersonalWatchCore/          # Shared Swift package
├── Apps/iOS/                           # iPhone setup, capture review and history
└── Apps/Watch/                         # Mercado, Recordatorio and Gasto
```

## Generate Xcode project on macOS

```bash
cd apple/PersonalWatchApp
brew install xcodegen # if needed
xcodegen generate
open PersonalWatchApp.xcodeproj
```

After every `project.yml` change, close/reopen Xcode after regenerating the project:

```bash
xcodegen generate
open PersonalWatchApp.xcodeproj
```

The app and test targets use `GENERATE_INFOPLIST_FILE: YES`; do not add a source-controlled plist unless a later entitlement or privacy requirement needs one explicitly.

## Build target direction

- iOS app: configuration, endpoint, Keychain bootstrap, history/debug, WatchConnectivity fallback.
- watchOS app: fast capture buttons, dictation, outbox, direct HTTPS to BFF.
- PersonalWatchCore: shared payload contract, HMAC V2 signer, webhook client, outbox primitives.

The current schemes are `PersonalWatchAppiOS` and `PersonalWatchAppWatch`. Tests use `PersonalWatchAppUITests`, `PersonalWatchAppWatchUITests`, `PersonalWatchCoreTests` and the `PersonalWatchCoreTestHost` app. The display name is **Personal Watch App** on both platforms.

## Compatibility identifiers

The installed bundle IDs remain `dev.josegabjimenez.HermesCapture` and `dev.josegabjimenez.HermesCapture.watchkitapp`. The app Swift module identities `HermesCaptureiOS` and `HermesCaptureWatch`, existing App Intent identities, storage/Keychain keys and wire client values are preserved for installed data, saved Shortcuts and backend compatibility. These legacy names are not product branding. The [MVP contract](../../docs/PERSONAL_WATCH_APP_MVP.md) describes the unchanged three-action scope.

Both product targets include `Config/Signing.xcconfig`. Its optional ignored `Signing.xcconfig.local` supplies the existing personal Team and standard Apple Development selector; keep private identifiers out of source control.

## Current endpoint contract

Development builds should target a tailnet-only HTTPS BFF endpoint:

```text
https://<TAILSCALE_DNS_NAME>:8650/webhooks/mobile-capture-v1
```

Never commit the real route secret. Store it in Keychain and sync to Watch via a reviewed bootstrap flow.

## SwiftPM tests on macOS

Use the installed Apple toolchain with a command-scoped developer directory so XCTest is available:

```bash
cd apple/PersonalWatchApp/Packages/PersonalWatchCore
DEVELOPER_DIR=/Applications/Xcode-beta.app/Contents/Developer xcrun --find swift
DEVELOPER_DIR=/Applications/Xcode-beta.app/Contents/Developer xcrun swift --version
DEVELOPER_DIR=/Applications/Xcode-beta.app/Contents/Developer xcrun swift test
```

If plain `swift test` reports `no such module 'XCTest'` or `no such module 'Testing'`, inspect `which -a swift`, `echo "$TOOLCHAINS"`, and `xcode-select -p`; a standalone Swift toolchain is being selected instead of Xcode. Do not add `swift-corelibs-xctest` to this Apple package as a workaround because its macOS build expects private Foundation build flags.

## Linux limitation

Building the Apple applications requires macOS and Xcode. The shared package supports SwiftPM tests on Linux, but those tests do not validate Apple app compilation or physical-device behavior. Current verification and the unresolved Watch installation are recorded in [the device setup record](../../docs/XCODE_DEVICE_SETUP.md).

## Watch simulator UI acceptance

The Watch scheme has its own native XCTest UI target. Use an isolated, empty Watch/iPhone simulator pair with installed runtimes. Install the matching simulator parent iPhone app on that pair before the full suite; the plain unconfigured case checks companion setup. Never use real endpoints, secrets, or a physical device for these tests.

From the repository root, after setting `PWA_QA_WATCH_ID` to that owned simulator's identifier:

```bash
xcodegen generate --spec apple/PersonalWatchApp/project.yml
DEVELOPER_DIR=/Applications/Xcode-27.2.app/Contents/Developer xcodebuild test \
  -project apple/PersonalWatchApp/PersonalWatchApp.xcodeproj \
  -scheme PersonalWatchAppWatch \
  -destination "platform=watchOS Simulator,id=${PWA_QA_WATCH_ID}" \
  -parallel-testing-enabled NO \
  -resultBundlePath /private/tmp/pwa-watch-qa.xcresult \
  CODE_SIGNING_ALLOWED=NO > /private/tmp/pwa-watch-qa.log 2>&1
```

Choose fresh result/log paths for each complete run. Each test prints its unique `WATCH_UI_CASE` storage identity. Synthetic launches use an explicit in-memory `URLSessioning` adapter, rather than relying on watchOS `URLProtocol` support. They never create a network session or use WatchConnectivity. Fixtures, fake credentials and request auditing compile only in Debug simulator builds; physical and Release builds retain the real authenticated HTTPS path.

After a successful full run, inspect only the synthetic case directory in that simulator app container. The separate read-only verifier checks all case mappings, complete original payloads, retries, expense refresh correlation and actual intercepted request counts:

```bash
python3 -B apple/PersonalWatchApp/Verification/verify_watch_simulator_storage.py \
  --case-root "${PWA_QA_CASE_ROOT}" \
  --test-log /private/tmp/pwa-watch-qa.log \
  --report /private/tmp/pwa-watch-storage-report.json
```

`PWA_QA_CASE_ROOT` must be the target simulator app's `tmp/PersonalWatchSyntheticUI` directory. Missing positive-control audit files fail request-count checks. Screenshots remain in the XCTest result bundle. These tests verify Watch UI and durable local behavior; real private-network DNS, Siri routing, notification delivery and physical installation need separate evidence.

## Visual review before installation

For each interface change, use synthetic simulator tests to capture the affected screens and deliver the images or a short recording in chat. Include one important alternate path. Check that actions, amounts and messages stay readable at Watch size. Keep generated artifacts private.

For Gasto, use the isolated, paired QA simulators described above, with a matching companion app already installed on the simulated iPhone. Set `PWA_QA_PHONE_ID` and `PWA_QA_WATCH_ID` to their simulator UUIDs. Run this from the repository root in Bash.

```bash
set -eu
export DEVELOPER_DIR=/Applications/Xcode-27.2.app/Contents/Developer
cd apple/PersonalWatchApp
review=$(mktemp -d /private/tmp/pwa-review.XXXXXX)
xcodegen generate
xcodebuild test -project PersonalWatchApp.xcodeproj -scheme PersonalWatchAppiOS \
  -destination "platform=iOS Simulator,id=${PWA_QA_PHONE_ID}" -parallel-testing-enabled NO \
  -only-testing:PersonalWatchAppUITests/PersonalWatchAppUITests/testExpenseRequiresExplicitConfirmationBeforeCommit \
  -only-testing:PersonalWatchAppUITests/PersonalWatchAppUITests/testExpenseClarificationPreservesText \
  -resultBundlePath "$review/iPhone.xcresult" CODE_SIGNING_ALLOWED=NO
xcodebuild test -project PersonalWatchApp.xcodeproj -scheme PersonalWatchAppWatch \
  -destination "platform=watchOS Simulator,id=${PWA_QA_WATCH_ID}" -parallel-testing-enabled NO \
  -only-testing:PersonalWatchAppWatchUITests/PersonalWatchAppWatchUITests/testExpensePreviewNeedsExplicitConfirmationAndCommitsOnce \
  -only-testing:PersonalWatchAppWatchUITests/PersonalWatchAppWatchUITests/testExpenseClarificationPreservesTextWithoutConfirmation \
  -resultBundlePath "$review/Watch.xcresult" CODE_SIGNING_ALLOWED=NO
python3 -B Verification/export_expense_review.py --watch "$review/Watch.xcresult" \
  --iphone "$review/iPhone.xcresult" --version '0.3.7 (13)' --output "$review/gallery"
```

Supply the version and build tested on both simulators. The exporter checks each platform and test result, selects only the ten named PNG attachments, and creates a self-contained Gasto.html alongside the originals in a fresh folder. Copy the reviewed files to private project storage for sharing in chat. These four focused tests use a synthetic transport and keyboard entry. They cover the visible flow independently of speech recognition, pairing, network reachability and accounting.
