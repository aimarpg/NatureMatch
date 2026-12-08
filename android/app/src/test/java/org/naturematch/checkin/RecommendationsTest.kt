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
}
