# EduLens project review

## Five biggest hierarchy and density problems

| Rank | What a person saw | What changed |
| --- | --- | --- |
| 1 | **The parent entry was blank.** The signed-out navigator rendered an empty component. Even after supplying the missing entry point and web dependencies, a parent had nothing to read or tap. | The current entry directs parents to the paired Android phone for setup, lesson status and an activity to try together. [Before](screenshots/parent-entry-before.png) · [Current entry in Chrome](android/parent-status-chrome.png) |
| 2 | **The tutor put an empty conversation above the question.** A welcome message, fixed 400-pixel chat panel, preferences and a session identifier competed with the form. At a width of 390 pixels, Send began 671 pixels down. | The field now follows the title. Preferences collapse to one line, and messages appear as the conversation grows. Send now begins 136 pixels down on the same phone. [Before](screenshots/demo-phone-before.png) · [After](screenshots/demo-phone-after.png) |
| 3 | **The offline student screen offered three things to do at once.** A camera preview, two sets of instructions and disabled Start and Ask controls made Connect easy to miss. | The glasses prototype removed the phone tutoring screen. Setup now presents one connection action. The wearer starts and controls the lesson by voice. [Before](screenshots/student-tutor-before.png) · [Current Android setup](android/glasses-connect.png) |
| 4 | **The parent overview gave four inactive shortcuts the same prominence as learning activity.** “View All” and recent-session rows also looked actionable despite having no working destination. | Removed the four shortcuts and inert links. The overview remains a prototype with sample statistics. [Before](screenshots/parent-OverviewScreen-before.png) · [After](screenshots/parent-OverviewScreen-after.png) |
| 5 | **A disconnected device looked like a device with a dead battery.** The screen displayed 0% battery, a sample serial number, a firmware version, a recent sync time and a disconnect action. | The disconnected view now shows its actual connection state. Device readings and the disconnect action appear only with a connection. [Before](screenshots/parent-DeviceInfoScreen-before.png) · [After](screenshots/parent-DeviceInfoScreen-after.png) |

The 68-image Chrome gallery records the original project audit. The current Android build has separate evidence of glasses-only tutoring, including a locked-phone test and an in-lens diagram. The phone-screen hint from the earlier prototype is archived for comparison. [Current prototype and beta plan](../docs/engineering/meta-glasses-beta.md#prototype-evidence) · [Earlier phone-screen hint](android/prior-tap-prototype/glasses-hint.png)

## What was reviewed

The baseline contained 428 tracked files, including 211 Python files, 84 TypeScript or TSX files and 72 Markdown files. I inspected the file inventory, source and configuration, dependencies, route registrations, app entry points, screen components, test setup, development commands and documentation. I checked larger generated files such as package locks by their dependency graph and install behavior.

I ran the FastAPI application, both Expo clients and Google Chrome 158. The gallery covers every browser GET route, both interactive API manuals, the original OAuth helper, the student permission and session states, and all 23 parent screen components. The parent entry was opened normally. For unreachable parent screens, I used a temporary preview to mount each actual component. Some screens require a sample child or device. The student app used a temporary React Native Web adapter and Chrome’s synthetic camera. The gallery labels the route, app state, viewport and any stand-in. [All 68 Chrome screenshots](gallery.html)

## Other fixes

| Area | Change and evidence |
| --- | --- |
| Tutor responses | Removed the duplicate request handler that ran an event loop inside an active loop. Text, image and voice questions use the configured tutor. Each conversation has its own history and same-session requests are serialized. A missing provider key, a failed provider, and a reply rejected twice by the response validator no longer become successful answers. [API routes](../src/api/main.py) · [Tutoring engine](../src/ai/tutor_inference.py) · [Regression tests](../tests/api/test_tutor_routes.py) |
| Web demo and API docs | Browsers opening the service root reach the tutor. Programmatic JSON clients keep their original service index. The demo keeps the draft on errors, labels its controls and announces replies. Swagger and ReDoc now group operations by task. Removed the unused OAuth callback that raised a Chrome error. [Failed request](screenshots/demo-provider-unavailable.png) · [Swagger](screenshots/swagger-after.png) · [Demo](../web/index.html) |
| Media | Fixed the OCR method and result type, the vision route’s provider reference, the speech recognizer’s upload handling, and the MIME type for synthesized speech. Voice reply URLs retain the selected language. Ordinary provider SDK calls and OCR work run off the server event loop. Spoken answer-check requests now recognize “Is this answer correct?” [API routes](../src/api/main.py) · [Provider adapters](../src/ai/llm_service.py) · [Voice intent detection](../src/integration/voice_to_ai_bridge.py) |
| Live camera | The original phone-camera audit removed redundant image encoding and stopped capture and pending questions on disconnect. The current glasses implementation sends compressed video directly during a spoken lesson and releases the stream at the end. [Glasses client](../mobile/modules/edulens-glasses/android/src/main/java/ai/edulens/glasses/LessonLink.kt) · [Glasses server](../src/api/glasses.py) · [Earlier live session in Chrome](screenshots/student-session-fixture.png) |
| Parent client | Added the missing Expo entry and browser dependencies, removed the blank navigator and dummy sign-in identity, corrected API response handling, and repaired the TypeScript errors across screens, monitor events and theme references. Removed the unconfigured ESLint command, empty Jest command, and their unused direct dependencies. [Entry](../app/src/App.tsx) · [Package manifest](../app/package.json) · [API client](../app/src/services/api.ts) |
| Privacy and local storage | An obsolete, unused crypto import made the storage layer silently disable encryption. Restored encryption using the required dependency and private temporary directories. Fixed name and phone redaction cases. Profile creation now preserves explicit privacy opt-outs, and monitoring checks deny access when the profile or database is unavailable. [Storage](../src/privacy/local_storage_manager.py) · [Redaction](../src/privacy/data_minimizer.py) · [Profile and monitoring routes](../src/api/main.py) |
| Other runtime defects | Fixed time-of-day and weekday parsing when parental limits are reloaded, JSON serialization of handwriting coordinates, an unavailable PyTorch import that disabled the optimizer, a missing RSA padding import, and an exception name collision in the legacy command protocol. [Usage controls](../src/parental/usage_controller.py) · [Vision](../src/vision/handwriting_engine.py) · [Optimizer](../src/vision/model_optimizer.py) · [Certificates](../src/security/certificate_manager.py) · [Legacy protocol](../core/communication_protocol.py) |
| Setup and cleanup | Fixed the development server command, product coverage paths and incompatible duplicate test-tool requirements. Docker Make targets now select the product stack. Its Compose file drops the unused Redis service and test profile with a missing Dockerfile, preserves the application data volume, and mounts the curriculum used by the tutor. Removed three unreferenced generated file inventories and corrected stale documentation links. [Makefile](../Makefile) · [Product Compose](../configs/deployment/docker-compose.yml) · [Setup](../README.md) |
| Tests | Six new route tests exercise real FastAPI entry points with a local provider. Corrected an audio test that assumed normalization always raises the volume, a progress fixture that depended on time of day, and tests that used an obsolete enum or a raw string. Removed fallback mocks that silently replaced real integration components when an unrelated import failed. Fixed the OCR benchmark to read timing from the benchmark tool. Removed five timing tests that measured fixed sleeps or padded an existing OCR measurement, plus a test that wrote invented latency figures. A real end-to-end timing measurement remains open. [Local benchmarks](../tests/performance/test_latency_benchmarks.py) · [Route tests](../tests/api/test_tutor_routes.py) · [Integration fixtures](../tests/integration/conftest.py) |

## Items for review

| Priority | Finding and consequence | Decision or follow-up |
| --- | --- | --- |
| 1 | **There is no verified account boundary for child data.** Profile and history endpoints have no account authentication. The parent socket still accepts a caller-supplied identity. Live session metadata is available without ownership checks, and CORS allows all origins. | Choose how parent accounts, devices and children are linked. Enforce those relationships on HTTP and WebSocket operations before using real learner data outside local development. [API](../src/api/main.py) · [Live session list](../src/api/live_ws.py) |
| 2 | **Consent settings do not describe the whole camera and voice path.** Parent monitoring uses the older observation socket. The student live socket has a separate session registry. Notification on connection can depend on a parent request flag, and parent voice permissions are not enforced end to end. Five privacy-policy validator tests disagree with expected outcomes. | Decide which session protocol the product supports, when consent is required and which child settings take precedence. Exercise those choices through the real client and backend. [Observation and monitoring](../src/api/main.py) · [Broadcaster](../src/api/session_broadcaster.py) · [Validator](../src/privacy/coppa_validator.py) |
| 3 | **Data retention and capacity need explicit limits.** The REST server keeps conversations in process memory until deletion or restart. Each history grows, there is no expiry, and the upload routes lack a shared size limit. Hosted AI, and hosted speech when selected on the older routes, receive request content. | Set a retention period, upload limits, cache cleanup rules and provider data-handling expectations. Review API access logs too, since the older synthesis URL contains the text to speak. The glasses endpoint has a separate bounded, in-memory session. [REST sessions and audio](../src/api/main.py) · [Glasses endpoint](../src/api/glasses.py) · [Mobile privacy notes](../mobile/README.md) |
| 4 | **The parent companion has two dashboards and 23 disconnected prototype screens.** Progress and activity are generated locally. Pairing generates a demonstration code. Account, reset, export and several settings actions have no working service behind them. Some control screens assume a selected child without giving a way to select one there. | Decide whether the companion belongs in this release. It is a candidate for deletion as a separate client. If retained, select one dashboard and the first parent task to connect to real data. [Parent screens](../app/src/screens) · [Parent prototypes in Chrome](gallery.html#parent) |
| 5 | **Safety checks still differ across entry points.** The product now covers primary through high school. The browser and text tutor accept ages 6–18, profiles allow 3–18 and the older live socket accepts 4–18. The glasses pilot targets ages 13 and up, learning fractions. Image-native and live model replies use separate checks from the text tutor. The spoken tutoring flows also have different length and language instructions. | Choose the supported learners and validation requirements once, then share them across input modes. [Product direction](../concept_note.md) · [Profiles](../src/api/models.py) · [Live prompts](../src/api/live_tutor.py) · [Text tutor](../src/ai/tutor_inference.py) |
| 6 | **Notifications report delivery without contacting a delivery service.** Email, SMS and push branches log a message when a destination exists. With a default configuration, several flows produce no notification or history entry. | Choose whether this release needs device-local notifications or external delivery. Use a real delivery or explicit unavailable state for each supported channel. [Notification service](../src/parental/notification_service.py) |
| 7 | **Device pairing and certificates fail the compatibility tests.** Several device identifiers cannot be encoded in the certificate field the implementation uses. The two peers also derive a key using independently generated salt. | Confirm the supported glasses firmware and certificate format, then test a full pairing round trip against that implementation. [Certificates](../src/security/certificate_manager.py) · [Pairing](../src/security/pairing_protocol.py) |
| 8 | **OCR quality, layout recognition and edge performance miss existing expectations.** The real OCR endpoint read a clean sample, but textbook and worksheet accuracy tests fail. This Mac's PyTorch build lacks the quantization engine requested by the edge tests. The tested ONNX export also lacked its optional exporter dependency. The non-slow performance checks also exposed real speech-engine concurrency errors, missed speech latency targets and host-dependent CPU readings. | Pick target hardware, an inference backend and representative materials, then rerun the published budgets. The existing accuracy and CPU thresholds are preserved. [Vision tests](../tests/vision) · [Integration performance tests](../tests/integration/test_performance.py) |
| 9 | **The repository contains a second product-sized scaffold and historical deployment instructions.** The root Compose file, CLI, migration tools and packaged development agents belong to the legacy orchestration project. The product and scaffold still have distinct database schemas. The deployment guide still refers to absent Kubernetes manifests. Core installation also pulls multiple model and provider stacks for a text-only server. | Decide whether to archive or remove the scaffold and milestone reports. Confirm the supported install and deployment targets before splitting the dependency list or deleting historical instructions. [Repository map](../README.md) · [Root Compose](../docker-compose.yml) · [Deployment guide](../docs/architecture/deployment_guide.md) · [Dependencies](../requirements.txt) |
| 10 | **Quality checks exercise different parts of the project.** The merge gate omits compliance, integration, parental, secure communication and vision suites. Three legacy scaffold test modules are excluded at collection. The full lint configuration reports thousands of style and maintenance findings, including unused imports and variables. | The consent integration test expects an exception from an empty block guarded by a mock. Replace it with a real processing request that exercises consent. Decide which remaining checks should block a release. [Test configuration](../tests/conftest.py) · [Lint and coverage configuration](../pyproject.toml) |

## Verification

| Check | Result |
| --- | --- |
| Existing merge gate | **794 passed.** The baseline with its audio dependencies installed had 787 passes and one intermittent normalization failure. |
| Full default Python suite | **1,166 passed, 32 failed, 133 skipped.** The baseline had 1,130 passes, 50 failures, nine setup errors and 142 skips. Six route tests were added and six synthetic benchmark tests were removed. Both default runs used `--no-cov`. |
| Opt-in performance checks | **107 passed, 14 failed, 3 skipped.** This run selected non-slow performance tests from the performance, AI and integration directories. Long soak tests and hardware-specific checks remain outside this measurement. These counts overlap the default collection. |
| Parent and student TypeScript | Both passed `tsc --noEmit`. The original parent project had 93 TypeScript errors. The parent also passed a clean `npm ci` and opened its tutor link in Chrome. |
| Browser and camera | Submitted a failed request and checked the draft, changed age and subject, completed a synthetic tutoring turn, confirmed the live server received a camera frame and cleared it on Stop, and opened every GET route. All 68 screenshots decode and the gallery fits a 390-pixel viewport. |
| Real database and OCR | Used an in-memory SQLite database to create, update and delete a synthetic profile, verify opt-outs and test the monitoring lookup. Local Tesseract read a generated PNG through the homework upload endpoint. The endpoint rejected an empty upload. |
| Voice | The recognizer received the uploaded bytes and the temporary file was deleted. The synthesizer route returned the correct MP3 and WAV media types. Both route checks used local audio-engine stand-ins. The opt-in performance suite separately exercised local Whisper and speech synthesis with synthetic inputs. |
| Source and configuration | Python syntax, JSON and YAML parsing, undefined-name and redefinition checks, product Docker Compose validation and `git diff --check` passed. The full configured Python linter reports **9,723** diagnostics. [Complete lint output](lint-findings.txt) |

The browser sessions used local sample data. Cloud AI response quality, production PostgreSQL, a built Docker image, native Android or iOS hardware, live speech quality, physical glasses and GPU behavior were unverified. The loopback server serves the demo and reports degraded tutoring because the selected cloud provider has no credentials.

## Failing checks by file

The default suite and the additional performance run are listed separately so a skipped case in the default run can be traced to its opt-in result. Each name is a pytest test identifier under its linked source file.

### Default suite

**[tests/compliance/test_coppa_compliance.py](../tests/compliance/test_coppa_compliance.py)**

- `TestDataCollectionValidation::test_sensitive_visual_data_not_stored`
- `TestConsentValidation::test_missing_consent_critical`
- `TestThirdPartyValidation::test_secondary_use_violation`
- `TestComplianceReportGeneration::test_compliant_scenario_passes`
- `TestIntegration::test_end_to_end_compliance_check`

**[tests/integration/test_privacy_integration.py](../tests/integration/test_privacy_integration.py)**

- `TestConsentFlowIntegration::test_consent_required_before_processing`

**[tests/parental/test_parental_controls.py](../tests/parental/test_parental_controls.py)**

- `TestNotificationService::test_notification_history`
- `TestNotificationService::test_notification_throttling`
- `TestNotificationService::test_send_concern_alert`
- `TestNotificationService::test_send_daily_summary`
- `TestIntegration::test_complete_workflow`

**[tests/security/test_secure_communication.py](../tests/security/test_secure_communication.py)**

- `TestCertificateManager::test_certificate_expiration_detection`
- `TestCertificateManager::test_certificate_pinning`
- `TestCertificateManager::test_certificate_unpinning`
- `TestCertificateManager::test_generate_device_certificate_ec`
- `TestCertificateManager::test_generate_device_certificate_rsa`
- `TestCertificateManager::test_get_certificate_info`
- `TestCertificateManager::test_validate_self_signed_certificate`
- `TestPairingProtocol::test_key_exchange`
- `TestIntegration::test_complete_pairing_and_communication`

**[tests/vision/test_edge_performance.py](../tests/vision/test_edge_performance.py)**

- `TestModelOptimization::test_quantization_int8`
- `TestModelOptimization::test_onnx_conversion`
- `TestModelOptimization::test_device_optimization`
- `TestModelOptimization::test_optimization_pipeline`
- `TestEdgeRuntime::test_performance_tracking`
- `TestEdgeIntegration::test_optimization_preserves_accuracy`
- `TestEdgeIntegration::test_adaptive_quality_switching`

**[tests/vision/test_layout_analysis.py](../tests/vision/test_layout_analysis.py)**

- `TestLayoutRegion::test_region_overlap`
- `TestLayoutAnalyzer::test_classify_region_multiple_choice`

**[tests/vision/test_ocr_accuracy.py](../tests/vision/test_ocr_accuracy.py)**

- `TestOCREngine::test_simple_text_recognition`
- `TestOCREngine::test_textbook_page_recognition`
- `TestOCREngine::test_worksheet_recognition`

### Opt-in performance run

**[tests/performance/test_latency_benchmarks.py](../tests/performance/test_latency_benchmarks.py)**

- `TestASRLatency::test_asr_transcription_latency`
- `TestASRLatency::test_asr_streaming_latency`

**[tests/performance/test_memory_usage.py](../tests/performance/test_memory_usage.py)**

- `TestBaselineMemory::test_python_baseline_memory`
- `TestMemoryLeaks::test_tts_memory_leak`

**[tests/performance/test_resource_usage.py](../tests/performance/test_resource_usage.py)**

- `TestCPUUtilization::test_asr_cpu_usage`
- `TestCPUUtilization::test_tts_cpu_usage`
- `TestCPUUtilization::test_idle_cpu_usage`

**[tests/performance/test_stress.py](../tests/performance/test_stress.py)**

- `TestRecovery::test_graceful_degradation`

**[tests/performance/test_throughput.py](../tests/performance/test_throughput.py)**

- `TestASRThroughput::test_asr_concurrent_processing`
- `TestConcurrentRequests::test_concurrent_asr_requests`
- `TestConcurrentRequests::test_concurrent_tts_requests`

**[tests/integration/test_performance.py](../tests/integration/test_performance.py)**

- `TestCPUUsage::test_idle_cpu_usage`
- `TestCPUUsage::test_active_processing_cpu`
- `TestCPUUsage::test_data_minimization_cpu`

