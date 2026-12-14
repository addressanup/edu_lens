PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
ANDROID_APK := mobile/android/app/build/outputs/apk/release/app-release.apk

.PHONY: test-gate android-gate android-checks packaged-check android-phone-checks android-history packaged-performance serve
test-gate:
	$(PYTHON) -m scripts.verify_fast $(if $(REPORT),--report "$(REPORT)")

android-gate:
	$(PYTHON) -m scripts.verify_android $(if $(REPORT),--report "$(REPORT)")

android-checks:
	$(PYTHON) scripts/android_checks.py

packaged-check:
	$(PYTHON) scripts/packaged_app_smoke.py --apk $(ANDROID_APK)
	$(PYTHON) scripts/packaged_history.py --apk $(ANDROID_APK)
	$(PYTHON) -m scripts.verify_practice --apk $(ANDROID_APK)

android-phone-checks:
	$(PYTHON) -m scripts.verify_android --phone-only $(if $(REPORT),--report "$(REPORT)")

android-history:
	@$(PYTHON) scripts/android_history.py $(if $(REPORT),--report "$(REPORT)")

packaged-performance:
	@$(PYTHON) scripts/packaged_performance.py --apk $(ANDROID_APK) $(if $(REPORT),--report "$(REPORT)")

serve:
	$(PYTHON) -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log --ws-max-size 524288
