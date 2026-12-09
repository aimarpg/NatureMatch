package org.naturematch.checkin

import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AccountsTest {
    private val salt = PasswordHash.fromHex("00112233445566778899aabbccddeeff")

    // Vectors computed with Python hashlib.pbkdf2_hmac("sha256", ...). The web (auth.js) is
    // checked against the same values; see docs/accounts.md.
    @Test
    fun pbkdf2MatchesSharedVectors() {
        assertEquals("6f2acc6b0076843cde402bb78342374249b2fec22c70d1be502bd0e56113d107",
            PasswordHash.hex(PasswordHash.pbkdf2("correct horse battery staple", salt, 1)))
        assertEquals("dfb233c3b5065575ef404328c881a0cba71b7180f72298a2edc5ea5f3a4c02f9",
            PasswordHash.hex(PasswordHash.pbkdf2("correct horse battery staple", salt, 1000)))
        assertEquals("5d7cdb409b3fb20af272d5276cc4be8cfecedd1a966b1fb40b4ef533337ceafd",
            PasswordHash.hex(PasswordHash.pbkdf2("contraseña-€",
                PasswordHash.fromHex("a1b2c3d4e5f60718293a4b5c6d7e8f90"), PasswordHash.ITERATIONS)))
    }

    @Test
    fun pbkdf2MatchesTheJdkImplementation() {
        // The desktop JDK has PBKDF2WithHmacSHA256 (Android only from API 26).
        val password = "another pass phrase"
        val spec = PBEKeySpec(password.toCharArray(), salt, 2500, 256)
        val expected = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        assertEquals(PasswordHash.hex(expected), PasswordHash.hex(PasswordHash.pbkdf2(password, salt, 2500)))
    }

    @Test
    fun hexRoundTripsAndComparisonIsExact() {
        val bytes = PasswordHash.fromHex("00ff7f80")
        assertEquals("00ff7f80", PasswordHash.hex(bytes))
        assertTrue(PasswordHash.matches(bytes, PasswordHash.fromHex("00ff7f80")))
        assertFalse(PasswordHash.matches(bytes, PasswordHash.fromHex("00ff7f81")))
    }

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
}
