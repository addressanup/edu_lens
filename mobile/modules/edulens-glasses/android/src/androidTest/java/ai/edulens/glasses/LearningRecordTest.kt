package ai.edulens.glasses

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class LearningRecordTest {
  private fun sent(prefs: android.content.SharedPreferences, id: String) = PendingWrite(
    requireNotNull(prefs.getString("pending:$id", null)), prefs.getString("operation:$id", null),
    prefs.getString("entry:$id", null), prefs.getString("pendingDeleteToken:$id", null))

  private fun JSONObject.withReceiptFields(): JSONObject {
    val receipts = JSONObject()
    val entries = getJSONArray("entries")
    for (idx in 0 until entries.length()) {
      val id = entries.getJSONObject(idx).getString("lessonId")
      if (id.startsWith("legacy-")) receipts.put(id, "a".repeat(80))
    }
    return put("legacyDeleteTokens", receipts).put("unconfirmedRemovals", JSONArray())
  }

  @Test fun practiceUsesTheLatestExposureAndAnswerEvenAfterManyRepeatedLessons() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("prior-" + UUID.randomUUID(), 0)
    fun lesson(number: Int, check: FractionCheck) = LessonReport(number.toLong(), 20, 1, 1, 0, null,
      check = check, lessonId = UUID(0, number.toLong()).toString())
    val gap = lesson(1, FractionCheck(5, "revisit", reasoningStatus = "misconception",
      gap = "scale_factor", comparison = "different", elapsedDays = 4))
    val offer = lesson(2500, FractionCheck(5, "asked"))
    val edit = prefs.edit().storeEntry(gap.lessonId, gap.json())
    for (i in 2 until 2500) {
      val report = lesson(i, FractionCheck(0, "matched", reasoningStatus = "valid"))
      edit.storeEntry(report.lessonId, report.json())
    }
    edit.storeEntry(offer.lessonId, offer.json()).apply()
    val start = System.nanoTime()
    val history = priorAttempts(ctx, prefs)
    val next = System.nanoTime()
    val repeat = priorAttempts(ctx, prefs)
    val end = System.nanoTime()
    android.util.Log.i("EduLensPractice", "reports=2500 firstUs=${(next - start) / 1000} repeatUs=${(end - next) / 1000}")
    assertEquals(history.toString(), repeat.toString())
    assertEquals(3, history.length())
    assertEquals("asked", history.getJSONObject(0).getString("result"))
    assertEquals(2499L, history.getJSONObject(1).getLong("started"))
    val prior = history.getJSONObject(2)
    assertEquals(5, prior.getInt("item"))
    assertEquals("scale_factor", prior.getString("gap"))
    assertFalse(prior.has("comparison") || prior.has("elapsedDays"))
    assertEquals(gap, LearningRecord.report(prefs, gap.lessonId))

    LearningRecord.flag(prefs, gap.lessonId)
    assertEquals(2, priorAttempts(ctx, prefs).length())
    LearningRecord.delete(prefs, offer.lessonId)
    assertEquals(1, priorAttempts(ctx, prefs).length())
    val changed = lesson(2499, FractionCheck(8, "revisit"))
    LearningRecord.save(prefs, changed)
    val fresh = priorAttempts(ctx, prefs)
    assertEquals(8, fresh.getJSONObject(0).getInt("item"))
    assertEquals(2498L, fresh.getJSONObject(1).getLong("started"))
  }

  @Test fun practiceUsesTheSummaryOnlyWhenNoAttemptsWereRestored() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("prior-" + UUID.randomUUID(), 0)
    val summary = FractionCheck(5, "matched", responded = true)
    val report = LessonReport(1, 20, 1, 1, 0, null, check = summary, attempts = emptyList())
    LearningRecord.save(prefs, report)
    val history = priorAttempts(ctx, prefs)
    assertEquals(1, history.length())
    val prior = history.getJSONObject(0)
    assertEquals(summary.item, prior.getInt("item"))
    assertEquals("matched", prior.getString("result"))
    assertFalse(prior.has("reasoningStatus") || prior.has("responded"))
    assertEquals(report, LearningRecord.report(prefs, report.lessonId))

    LearningRecord.save(prefs, report.copy(attempts = listOf(FractionCheck(0, "revisit"))))
    val updated = priorAttempts(ctx, prefs)
    assertEquals(1, updated.length())
    assertEquals(0, updated.getJSONObject(0).getInt("item"))
    LearningRecord.flag(prefs, report.lessonId)
    assertEquals(0, priorAttempts(ctx, prefs).length())
  }

  @Test fun practiceFitsAnOfferForEveryItemAndAnOlderAnswerForEverySkill() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("prior-" + UUID.randomUUID(), 0)
    val items = fractionChecks(ctx).filterValues { !it.optBoolean("retired") }
    val answers = items.keys.map { FractionCheck(it, "matched", reasoningStatus = "valid") }
    val offers = items.keys.map { FractionCheck(it, "asked") }
    LearningRecord.save(prefs, LessonReport(1, 20, 40, 40, 0, null, attempts = answers + offers))
    val history = priorAttempts(ctx, prefs)
    assertEquals(items.size + items.values.distinctBy { it.getString("skill") }.size, history.length())
    assertTrue(history.length() <= 24)
    for (i in offers.indices) assertEquals("asked", history.getJSONObject(i).getString("result"))
    for (i in offers.size until history.length()) assertEquals("matched", history.getJSONObject(i).getString("result"))
  }

  @Test fun warmIndexKeepsStableOrderAndNewerPendingWritesAcrossAcknowledgement() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("warm-index-" + UUID.randomUUID(), 0)
    fun report(number: Int, stamp: Long) = LessonReport(stamp, 20, 1, 1, 0, null,
      lessonId = UUID(0, number.toLong()).toString())
    fun delta(vararg reports: LessonReport) = JSONObject().put("entries", JSONArray(reports.map { it.json() }))
      .put("flagged", JSONArray()).put("removed", JSONArray()).put("reviewDeleted", JSONArray()).withReceiptFields()

    val earlier = report(1, 10)
    val newer = report(3, 20)
    LearningRecord.applySync(prefs, "owner", delta(earlier, newer), emptyMap(), true)
    val initial = LearningRecord.index(prefs)
    val local = report(2, 20)
    LearningRecord.save(prefs, local)
    val queued = LearningRecord.index(prefs)
    assertEquals(listOf(newer.lessonId, earlier.lessonId), initial.history.map { it.id })
    assertEquals(listOf(local.lessonId, newer.lessonId, earlier.lessonId), queued.history.map { it.id })
    val sentFirst = sent(prefs, local.lessonId)
    val edited = local.copy(seconds = 42)
    LearningRecord.save(prefs, edited)
    LearningRecord.applySync(prefs, "owner", delta(local), mapOf(local.lessonId to sentFirst), false)
    assertEquals(1, LearningRecord.pending(prefs))
    assertEquals(edited, LearningRecord.report(prefs, local.lessonId))
    LearningRecord.applySync(prefs, "owner", delta(edited), mapOf(local.lessonId to sent(prefs, local.lessonId)), false)
    val confirmed = LearningRecord.index(prefs)
    assertSame(queued.history, confirmed.history)
    assertEquals(1, queued.pending)
    assertEquals(0, confirmed.pending)

    val remote = report(4, 21)
    LearningRecord.applySync(prefs, "owner", delta(remote), emptyMap(), false)
    LearningRecord.save(prefs, edited.copy(started = 9))
    assertEquals(listOf(remote.lessonId, newer.lessonId, earlier.lessonId, local.lessonId),
      LearningRecord.index(prefs).history.map { it.id })
    assertEquals(1, LearningRecord.pending(prefs))
  }

  @Test fun reportActionsRequireBothTheOpenSessionAndExactId() = runBlocking {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = settings(ctx)
    val old = LessonReport(41, 5, 2, 1, 0, null)
    val newer = old.copy(lessonId = UUID.randomUUID().toString(), seconds = 10)
    old.save(prefs)
    val session = LearningRecord.selection(ctx).session
    assertEquals(old, LearningRecord.withReport(ctx, session, old.lessonId) { _, lesson -> lesson })
    // The file picker is open while a different guest report replaces the original.
    newer.save(prefs)
    assertTrue(runCatching {
      LearningRecord.withReport(ctx, session, old.lessonId) { _, _ -> fail("Exported the wrong report") }
    }.exceptionOrNull() is IllegalStateException)
    // Even if the same ID exists on return, the old session cannot delete it.
    LearningRecord.close(ctx)
    assertTrue(runCatching {
      LearningRecord.withReport(ctx, session, newer.lessonId) { _, _ -> LessonReport.delete(prefs, newer.lessonId) }
    }.exceptionOrNull() is IllegalStateException)
    assertEquals(newer, LessonReport.read(prefs))
    assertTrue(LessonReport.delete(prefs, newer.lessonId))
  }

  /** Run in two installations with an app-data reset between them, using disposable learner keys. */
  @Test fun restoreConfirmedHomePractice() = runBlocking {
    val args = InstrumentationRegistry.getArguments()
    val key = args.getString("recordKey")
    val sibling = args.getString("siblingKey")
    val mode = args.getString("recordMode")
    assumeNotNull(key, sibling, mode)
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    assertNull(LearningRecord.selected(ctx))
    LearningRecord.open(ctx, key!!)
    val local = requireNotNull(LearningRecord.selected(ctx))
    val stamp = requireNotNull(args.getString("recordStamp")).toLong()
    if (mode == "save") {
      assertTrue(LearningRecord.reports(local).isEmpty())
      LearningRecord.setProfile(ctx, "High school", "Review later", "Slower speech", 0)
      // A form opened before that save still holds revision zero, even after a refresh.
      LearningRecord.refresh(ctx)
      val conflict = runCatching { LearningRecord.setProfile(ctx, "Middle school", "Review later", "Spoken only", 0) }
      assertTrue(conflict.exceptionOrNull()?.message?.contains("another device") == true)
      assertEquals("Slower speech", LearningRecord.profile(local)?.getString("support"))
      assertEquals(1, LearningRecord.profile(local)?.getInt("revision"))
      val stale = JSONObject().put("revision", 0).put("stage", "Middle school").put("goal", "Review later")
        .put("support", "Spoken only").put("language", "English").put("mutationId", UUID.randomUUID().toString())
      local.edit().putString("pendingProfile", stale.toString()).commit()
      LearningRecord.close(ctx)
      LearningRecord.open(ctx, key)
      assertTrue(LearningRecord.signedIn())
      assertFalse(local.contains("pendingProfile"))
      assertTrue(local.getString("syncNotice", null)?.contains("another device") == true)
      val report = LessonReport(stamp, 65, 6, 5, 1, "equivalent_fractions", true, FractionCheck(0, "matched", true))
      LearningRecord.save(local, report)
      assertTrue(LearningRecord.pending(local, report.lessonId))
      LearningRecord.refresh(ctx)
      assertFalse(LearningRecord.pending(local, report.lessonId))
      val offline = report.copy(started = stamp + 1, lessonId = UUID.randomUUID().toString())
      LearningRecord.save(local, offline)
      assertTrue(LearningRecord.pending(local, offline.lessonId))
    } else {
      val entries = LearningRecord.reports(local)
      assertEquals(listOf(stamp), entries.map { it.started })
      assertEquals("matched", entries.single().check?.result)
      assertEquals("Slower speech", LearningRecord.profile(local)?.getString("support"))
      LearningRecord.open(ctx, sibling!!)
      assertTrue(LearningRecord.reports(requireNotNull(LearningRecord.selected(ctx))).isEmpty())
      LearningRecord.open(ctx, key)
      LearningRecord.flag(local, entries.single().lessonId)
      LearningRecord.refresh(ctx)
      assertTrue(LearningRecord.flagged(local, entries.single().lessonId))
      LearningRecord.delete(local, entries.single().lessonId)
      LearningRecord.refresh(ctx)
      LearningRecord.close(ctx)
      LearningRecord.open(ctx, key)
      assertTrue(LearningRecord.reports(local).isEmpty())
    }
    LearningRecord.close(ctx)
  }

  @Test fun fullSnapshotReconcilesConfirmedHistoryAndKeepsOfflineChanges() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("restore-test", 0)
    prefs.edit().clear().commit()
    val report = LessonReport(1, 65, 6, 5, 1, "equivalent_fractions", true, FractionCheck(0, "matched", true))
    fun old(stamp: Long) = report.copy(started = stamp, lessonId = "legacy-$stamp")
    val original = JSONObject().put("entries", JSONArray((1L..5L).map { old(it).json() }))
      .put("flagged", JSONArray(listOf("legacy-1", "legacy-2"))).put("removed", JSONArray()).put("cursor", 2)
      .put("syncToken", "old").put("fullSnapshot", true).put("reviewDeleted", JSONArray())
    LearningRecord.applySync(prefs, "test-owner", original.withReceiptFields(), emptyMap(), true)
    LearningRecord.save(prefs, old(6))
    LearningRecord.flag(prefs, "legacy-3")
    LearningRecord.delete(prefs, "legacy-4")
    LearningRecord.save(prefs, old(7))
    val restored = JSONObject().put("entries", JSONArray(listOf(1L, 4L, 7L, 8L).map { old(it).json() }))
      .put("flagged", JSONArray(listOf("legacy-8"))).put("removed", JSONArray()).put("cursor", 2)
      .put("reviewDeleted", JSONArray(listOf("legacy-5")))
      .put("syncToken", "restored").put("fullSnapshot", true)
    // Flag and delete arrived on the phone while a save request was in flight.
    val uploads = mapOf("legacy-3" to PendingWrite("save", null, old(3).json().toString()),
      "legacy-7" to sent(prefs, "legacy-7"))
    LearningRecord.applySync(prefs, "test-owner", restored.withReceiptFields(), uploads, false)
    assertEquals(listOf(8L, 7L, 6L, 3L, 1L), LearningRecord.index(prefs).history.map { it.started })
    assertFalse(LearningRecord.flagged(prefs, "legacy-1"))
    assertFalse(LearningRecord.flagged(prefs, "legacy-2"))
    assertTrue(LearningRecord.flagged(prefs, "legacy-3"))
    assertTrue(LearningRecord.flagged(prefs, "legacy-8"))
    assertEquals(3, LearningRecord.pending(prefs))
    assertEquals("remove", prefs.getString("pending:legacy-4", null))
    assertEquals("restored", prefs.getString("syncToken", null))
  }

  @Test fun upgradesLegacyPendingWorkOnlyOnce() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("legacy-journal", 0)
    val entry = """{"started":61,"seconds":10,"questions":1,"answers":1,"cues":0}"""
    prefs.edit().clear().putString("entry:57", "{").putString("pending:57", "save")
      .putString("entry:61", entry).putBoolean("flag:61", true)
      .putString("pending:61", "flag").putString("pending:55", "remove")
      .putLong("cursor", 1).putString("syncToken", "old").commit()
    repeat(2) {
      migrateJournal(prefs)
      assertFalse(prefs.contains("cursor"))
      assertTrue(prefs.getBoolean("needsRecovery", false))
      assertEquals("{", prefs.getString("entry:57", null))
      assertEquals("save", prefs.getString("recovery:pending:57", null))
      assertEquals("legacy-61", LearningRecord.reports(prefs).single().lessonId)
      assertNull(LearningRecord.reports(prefs).single().heard)
      assertTrue(LearningRecord.flagged(prefs, "legacy-61"))
      assertEquals("remove", prefs.getString("pending:legacy-55", null))
      assertEquals(2, LearningRecord.pending(prefs))
    }
  }

  @Test fun unknownLegacyDeletionsProtectUnsentAndChangedWorkAcrossBatches() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    for (count in listOf(101, 250)) {
      val prefs = ctx.getSharedPreferences("batch-$count", 0)
      prefs.edit().clear().commit()
      fun old(i: Int) = LessonReport(i.toLong(), 91, 2, 1, 0, null, lessonId = "legacy-$i")
      val owner = "synthetic-owner"
      for (i in 1..count) LearningRecord.save(prefs, old(i))
      val uploaded = (1..100).associate { "legacy-$it" to sent(prefs, "legacy-$it") }
      // Requeue the identical action and body, which still requires its own acknowledgement.
      LearningRecord.save(prefs, old(1))
      LearningRecord.flag(prefs, "legacy-2")
      LearningRecord.flag(prefs, "legacy-$count")
      LearningRecord.delete(prefs, "legacy-3")
      val markers = listOf("legacy-2", "legacy-3", "legacy-4", "legacy-$count")
      val overview = JSONObject().put("entries", JSONArray((1..100).filterNot { "legacy-$it" in markers }.map { old(it).json() }))
        .put("flagged", JSONArray()).put("removed", JSONArray()).put("reviewDeleted", JSONArray(markers))
        .put("fullSnapshot", true).put("cursor", 3).put("syncToken", "synthetic")
      LearningRecord.applySync(prefs, owner, overview.withReceiptFields(), uploaded, true)
      val remaining = (101 until count).map { "legacy-$it" }.toSet() + "legacy-1"
      assertEquals(remaining, prefs.all.keys.filter { it.startsWith("pending:") }.map { it.substringAfter(':') }.toSet())
      assertEquals(setOf(2L, 4L, count.toLong()), LearningRecord.unresolved(prefs).map { it.started }.toSet())
      assertTrue(LearningRecord.reports(prefs).none { it.lessonId in markers })
      val copy = LearningRecord.unresolved(prefs).single { it.started == count.toLong() }
      assertTrue(LearningRecord.unresolvedFlagged(prefs, copy.lessonId))

      // Load a second installation with the same on-disk journal (only disposable preferences).
      val reopened = ctx.getSharedPreferences("restart-$count", 0)
      val disk = reopened.edit().clear()
      for ((key, value) in prefs.all) when (value) {
        is String -> disk.putString(key, value)
        is Boolean -> disk.putBoolean(key, value)
        is Long -> disk.putLong(key, value)
        is Int -> disk.putInt(key, value)
      }
      assertTrue(disk.commit())
      assertEquals(LearningRecord.unresolved(prefs), LearningRecord.unresolved(reopened))
      assertTrue(LearningRecord.resolveLocal(reopened, copy.lessonId, true))
      assertFalse(LearningRecord.resolveLocal(reopened, copy.lessonId, true))
      assertEquals(copy, LearningRecord.report(reopened, copy.lessonId))
      assertEquals("flag", reopened.getString("pending:${copy.lessonId}", null))
      val discarded = LearningRecord.unresolved(reopened).first().lessonId
      assertTrue(LearningRecord.resolveLocal(reopened, discarded, false))
      assertNull(LearningRecord.report(reopened, discarded))
      assertFalse(LearningRecord.pending(reopened, discarded))
      LearningRecord.applySync(reopened, owner, overview.withReceiptFields(), emptyMap(), true)
      assertEquals(1, LearningRecord.unresolved(reopened).size)
      assertTrue(LearningRecord.pending(reopened, copy.lessonId))
      // The second phone's independent keep decision targets the same replacement.
      assertTrue(LearningRecord.resolveLocal(prefs, copy.lessonId, true))
      assertEquals(copy, LearningRecord.report(prefs, copy.lessonId))
    }
  }

  @Test fun migratedPendingFlagIsHeldUntilTheFamilyChooses() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("migrated-review", 0)
    prefs.edit().clear().putString("entry:314", """{"started":314,"seconds":91,"questions":2,"answers":1,"cues":0}""")
      .putString("pending:314", "flag").putBoolean("flag:314", true).commit()
    migrateJournal(prefs)
    val response = JSONObject().put("entries", JSONArray()).put("flagged", JSONArray()).put("removed", JSONArray())
      .put("reviewDeleted", JSONArray(listOf("legacy-314"))).put("fullSnapshot", false)
    val uploaded = mapOf("legacy-314" to sent(prefs, "legacy-314"))
    repeat(2) { LearningRecord.applySync(prefs, "learner", response.withReceiptFields(), uploaded, false) }
    val held = LearningRecord.unresolved(prefs).single()
    assertEquals(91L, held.seconds)
    assertTrue(LearningRecord.unresolvedFlagged(prefs, held.lessonId))
    assertEquals(0, LearningRecord.pending(prefs))
    assertTrue(LearningRecord.reports(prefs).isEmpty())
  }

  @Test fun lateUnprovenRemovalCannotAttachAReceiptToANewerLocalCopy() {
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    val prefs = ctx.getSharedPreferences("late-legacy-deletion", 0)
    prefs.edit().clear().commit()
    val original = LessonReport(314, 30, 1, 1, 0, null, lessonId = "legacy-314")
    val id = original.lessonId
    val authoritative = JSONObject().put("entries", JSONArray().put(original.json()))
      .put("flagged", JSONArray()).put("removed", JSONArray()).put("reviewDeleted", JSONArray()).withReceiptFields()
    LearningRecord.applySync(prefs, "owner", authoritative, emptyMap(), true)
    assertNotNull(prefs.getString("deleteToken:$id", null))
    LearningRecord.save(prefs, original.copy(seconds = 91))
    LearningRecord.delete(prefs, id)
    val outgoing = sent(prefs, id)
    assertNull(outgoing.deleteToken)
    assertNull(outgoing.raw)
    LearningRecord.save(prefs, original.copy(seconds = 110))
    authoritative.put("unconfirmedRemovals", JSONArray().put(id))
    LearningRecord.applySync(prefs, "owner", authoritative, mapOf(id to outgoing), true)
    assertEquals(110L, LearningRecord.report(prefs, id)?.seconds)
    assertNull(prefs.getString("deleteToken:$id", null))
    assertTrue(LearningRecord.pending(prefs, id))
  }

  @Test fun simultaneousLessonsRemainDistinctAfterSync() = runBlocking {
    val key = InstrumentationRegistry.getArguments().getString("collisionKey")
    assumeNotNull(key)
    val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    LearningRecord.open(ctx, key!!)
    try {
      val local = requireNotNull(LearningRecord.selected(ctx))
      val a = LessonReport(System.currentTimeMillis(), 3, 1, 1, 0, "ratios", heard = 1, displayed = 0)
      val b = a.copy(lessonId = UUID.randomUUID().toString(), source = "phone_stand", heard = 0, displayed = 1)
      LearningRecord.save(local, a)
      LearningRecord.save(local, b)
      LearningRecord.refresh(ctx)
      assertEquals(setOf(a, b), LearningRecord.reports(local).toSet())
      LearningRecord.flag(local, b.lessonId)
      val firstFlag = sent(local, b.lessonId)
      LearningRecord.save(local, b)
      val retry = sent(local, b.lessonId)
      assertEquals("flag", retry.action)
      assertNotEquals(firstFlag.operation, retry.operation)
      LearningRecord.delete(local, a.lessonId)
      LearningRecord.refresh(ctx)
      assertFalse(LearningRecord.pending(local, b.lessonId))
      // Force an authoritative full restore so a sticky local flag cannot mask a lost upload.
      assertTrue(local.edit().remove("cursor").remove("syncToken").commit())
      LearningRecord.close(ctx)
      LearningRecord.open(ctx, key)
      assertEquals(listOf(b), LearningRecord.reports(local))
      assertTrue(LearningRecord.flagged(local, b.lessonId))

      // Two 1.4 phones made different reports with the same clock. Keep the new
      // copy and its flag, restore the original, and sync an unrelated save too.
      val first = a.copy(lessonId = "legacy-92", started = 92L)
      LearningRecord.save(local, first)
      LearningRecord.refresh(ctx)
      val offline = first.copy(seconds = 88)
      LearningRecord.save(local, offline)
      LearningRecord.flag(local, offline.lessonId)
      LearningRecord.save(local, offline)
      val other = a.copy(lessonId = UUID.randomUUID().toString(), started = 99L)
      LearningRecord.save(local, other)
      LearningRecord.refresh(ctx)
      assertEquals(0, LearningRecord.pending(local))
      val both = LearningRecord.reports(local).filter { it.started == 92L }
      assertEquals(2, both.size)
      assertTrue(first in both)
      assertTrue(LearningRecord.flagged(local, both.single { it.seconds == 88L }.lessonId))
      assertFalse(LearningRecord.flagged(local, first.lessonId))
      assertEquals(other, LearningRecord.report(local, other.lessonId))

      // Reusing a confirmed, flagged ID for a different body must not mark the new lesson.
      LearningRecord.save(local, b.copy(seconds = 77))
      LearningRecord.refresh(ctx)
      assertTrue(local.edit().remove("cursor").remove("syncToken").commit())
      LearningRecord.refresh(ctx)
      val distinct = LearningRecord.reports(local).single { it.seconds == 77L }
      assertNotEquals(b.lessonId, distinct.lessonId)
      assertTrue(LearningRecord.flagged(local, b.lessonId))
      assertFalse(LearningRecord.flagged(local, distinct.lessonId))

      // A migrated phone deleted a different offline lesson at the same timestamp.
      // The first request has lost its body and can never identify the live 30-second report.
      val older = a.copy(lessonId = "legacy-93", started = 93L, seconds = 30L)
      LearningRecord.save(local, older)
      LearningRecord.refresh(ctx)
      assertNotNull(local.getString("deleteToken:${older.lessonId}", null))
      LearningRecord.save(local, older.copy(seconds = 91))
      LearningRecord.delete(local, older.lessonId)
      assertNull(sent(local, older.lessonId).deleteToken)
      LearningRecord.refresh(ctx)
      assertEquals(older, LearningRecord.report(local, older.lessonId))
      assertTrue(local.getString("syncNotice", null)?.contains("could not be confirmed") == true)
      LearningRecord.refresh(ctx)
      assertTrue(local.getString("syncNotice", null)?.contains("could not be confirmed") == true)
      // The family selects the restored report and explicitly confirms its removal.
      LearningRecord.delete(local, older.lessonId)
      assertNotNull(sent(local, older.lessonId).deleteToken)
      LearningRecord.refresh(ctx)
      assertNull(LearningRecord.report(local, older.lessonId))
      assertFalse(local.getString("syncNotice", null)?.contains("could not be confirmed") == true)

    } finally {
      LearningRecord.close(ctx)
    }
  }
}
