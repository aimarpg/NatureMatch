package org.naturematch.checkin

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RecommendationsTest {
    // The app bundles the web demo file (see app/build.gradle.kts). Unit tests run with the
    // module folder (android/app) as working directory.
    private val appDemo = Recommendations.parse(
        File("../../src/naturematch/web/static/demo/demo-data.json").readText()
    )

    private fun ids(list: List<RankedPlace>) = list.map { it.place.id }

    @Test
    fun stepFreeIsCheckedBeforeRanking() {
        val result = Recommendations.assess(appDemo, "quiet_studying", setOf("step_free"))
        assertEquals(listOf("NM-01", "EX-02", "EX-05"), ids(result.ranked))
        assertEquals(listOf("EX-03"), result.unknown.map { it.place.id })      // step_free not surveyed
        assertEquals(listOf("step_free"), result.unknown.single().needs)
        assertEquals(listOf("EX-04"), result.excluded.map { it.place.id })     // has steps
    }

    @Test
    fun withoutMustHavesEveryPlaceIsRankedByTheActivity() {
        val result = Recommendations.assess(appDemo, "exercising", emptySet())
        assertEquals(listOf("EX-04", "EX-05", "EX-03", "NM-01", "EX-02"), ids(result.ranked))
        assertTrue(result.unknown.isEmpty() && result.excluded.isEmpty())
        assertEquals(88.0, result.ranked.first().score!!, 0.0)
    }

    @Test
    fun aRecordedAbsenceExcludesEvenWhenAnotherNeedIsUnknown() {
        val result = Recommendations.assess(appDemo, "socialising", setOf("step_free", "tables", "benches"))
        assertEquals(listOf("NM-01"), ids(result.ranked))
        // EX-03 has unknown step_free but no tables: excluded, like the web.
        assertEquals(listOf("EX-02", "EX-03", "EX-04", "EX-05"), result.excluded.map { it.place.id })
        assertEquals(listOf("tables"), result.excluded.first { it.place.id == "EX-03" }.needs)
    }

    @Test
    fun missingReadingStaysMissingNotZero() {
        val courtyard = appDemo.first { it.id == "EX-02" }
        assertNull(courtyard.reading("noise"))
        assertEquals(6.0, courtyard.reading("occupancy")!!, 0.0)
        assertNull(courtyard.reading("uv"))   // not measured at all
    }

    @Test
    fun staleReadingsAreFlagged() {
        val lawn = appDemo.first { it.id == "EX-03" }
        assertTrue(lawn.hasStale)
        assertEquals(listOf("stale"), lawn.flaggedQualities)
        assertEquals(120L, appDemo.first { it.id == "NM-01" }.newestAgeSeconds)
    }

    // ---------- live API answers (GET /recommendations) ----------

    private val liveJson = """
        {"activity":"quiet_studying","demo":false,"recommended_place_id":null,"assessments":[
          {"place_id":"NM-01","station_id":"NM-01","name":"Campus garden","activity":"quiet_studying",
           "suitable":false,"score":null,"status":"insufficient_data","accessibility":"unknown",
           "reasons":["noise: 120 ADC counts (100% fit for the activity)","light: missing"],
           "measured_at":"2026-12-10T10:00:00Z",
           "factors":{
             "noise":{"observation":{"id":"a","station_id":"NM-01","metric":"noise","value":120.0,
               "unit":"ADC counts","ts":"2026-12-10T10:00:00Z","quality":"ok"},"status":"used","suitability":1.0,"weight":0.45},
             "light":{"observation":null,"status":"missing","suitability":null,"weight":0.15},
             "occupancy":{"observation":{"id":"b","station_id":"NM-01","metric":"occupancy","value":3.0,
               "unit":"people","ts":"2026-12-10T09:00:00.500+00:00","quality":"ok"},"status":"stale","suitability":null,"weight":0.25}
           }}]}
    """.trimIndent()

    private val now = Iso.parseMillis("2026-12-10T10:01:00Z")!!

    @Test
    fun liveAnswerKeepsMissingAndStaleApart() {
        val rec = Recommendations.parseLive(liveJson, now)
        assertNull(rec.recommendedId)
        val item = rec.places.single()
        assertNull(item.score)
        assertEquals("insufficient_data", item.status)
        val place = item.place
        assertEquals(120.0, place.reading("noise")!!, 0.0)
        assertNull(place.reading("light"))              // missing stays missing, never zero
        assertEquals("missing", place.measurements.first { it.metric == "light" }.quality)
        assertEquals("stale", place.measurements.first { it.metric == "occupancy" }.quality)
        assertEquals(60L, place.newestAgeSeconds)       // the missing reading has no time
        assertEquals("ADC counts", place.measurements.first { it.metric == "noise" }.unit)
        assertTrue(place.access.values.all { it == null })   // access is unknown, not "no"
    }

    @Test
    fun liveMustHavesListPlacesAsUnknownInsteadOfRanking() {
        val rec = Recommendations.parseLive(liveJson, now)
        val open = Recommendations.assessLive(rec, emptySet())
        assertEquals(listOf("NM-01"), ids(open.ranked))
        val filtered = Recommendations.assessLive(rec, setOf("step_free"))
        assertTrue(filtered.ranked.isEmpty())
        assertEquals(listOf("step_free"), filtered.unknown.single().needs)
        assertTrue(filtered.excluded.isEmpty())
    }

    @Test
    fun recommendedPlaceGoesFirst() {
        val two = """
            {"activity":"socialising","demo":true,"recommended_place_id":"b","assessments":[
              {"place_id":"a","station_id":"sa","name":"A","score":90,"status":"below_threshold","reasons":[],"factors":{}},
              {"place_id":"b","station_id":"sb","name":"B","score":80,"status":"suitable","reasons":[],"factors":{}}]}
        """.trimIndent()
        val result = Recommendations.assessLive(Recommendations.parseLive(two, now), emptySet())
        assertEquals(listOf("b", "a"), ids(result.ranked))
        assertTrue(result.ranked[0].recommended && result.ranked[0].place.example)
    }

    @Test
    fun checkinSummaryIsOnlyTotals() {
        val c = Recommendations.parseSummary(
            """{"station_id":"NM-01","checked_in_now":2,"visits":5,"people":3,"window_hours":24.0,"people_total":7}"""
        )
        assertEquals(CheckinSummary(checkedInNow = 2, people = 3, windowHours = 24), c)
        val matched = Recommendations.parseSummary(
            """{"checked_in_now":2,"people":2,"window_hours":24,"with_activity_inside":1,
               "with_activity_by_activity":{"socialising":1},"match_window_s":20}"""
        )
        assertEquals(1, matched.withActivityInside)
        assertEquals(mapOf("socialising" to 1), matched.withActivityByActivity)
    }

    @Test
    fun isoTimestampsFromTheApi() {
        assertEquals(0L, Iso.parseMillis("1970-01-01T00:00:00Z"))
        assertEquals(1500L, Iso.parseMillis("1970-01-01T00:00:01.5Z"))
        assertEquals(1234L, Iso.parseMillis("1970-01-01T00:00:01.234567"))   // no offset: UTC
        assertEquals(-3_600_000L, Iso.parseMillis("1970-01-01T00:00:00+01:00"))
        assertNull(Iso.parseMillis("yesterday"))
    }
}
