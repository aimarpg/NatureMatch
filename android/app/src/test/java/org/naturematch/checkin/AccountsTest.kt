package org.naturematch.checkin

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

// Accounts are checked by the API (tests/integration/test_accounts_api.py). The phone validates
// with the same messages first and reads the API's error bodies.
class AccountsTest {
    @Test
    fun validRegistrationHasNoErrors() {
        assertTrue(AccountRules.validate("  Leire ", "Someone@Example.org ", "12345678", "12345678").isEmpty())
        assertEquals("someone@example.org", AccountRules.normalizeEmail("  Someone@Example.org "))
    }

    @Test
    fun registrationErrorsMatchTheWebMessages() {
        val errors = AccountRules.validate(" ", "not-an-email", "short", "other")
        assertEquals("Enter your name.", errors["name"])
        assertEquals("Enter a valid email address.", errors["email"])
        assertEquals("Use at least 8 characters.", errors["password"])
        assertEquals("The passwords don't match.", errors["confirm"])
        assertEquals("Use 60 characters or fewer.", AccountRules.validate("x".repeat(61), "a@b.co", "12345678", null)["name"])
    }

    @Test
    fun apiErrorBodiesAreRead() {
        val taken = """{"detail":"There is already an account with this email. Log in instead.",
            "errors":{"email":"There is already an account with this email. Log in instead."}}"""
        assertEquals(mapOf("email" to AccountRules.EMAIL_TAKEN), Api.fieldErrors(taken))
        assertEquals(AccountRules.WRONG_LOGIN, Api.detail("""{"detail":"Email or password is incorrect."}"""))
        assertTrue(Api.fieldErrors("""{"detail":"x"}""").isEmpty())
        // FastAPI validation errors have a list as detail: not shown as a message.
        assertNull(Api.detail("""{"detail":[{"loc":["body","email"]}]}"""))
        assertNull(Api.detail("not json"))
    }
}
