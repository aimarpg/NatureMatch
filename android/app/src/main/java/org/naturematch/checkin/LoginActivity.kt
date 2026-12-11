package org.naturematch.checkin

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.button.MaterialButton
import com.google.android.material.chip.ChipGroup
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * Log in / sign up (start screen). Same flow and wording as login.html on the web.
 * Accounts are stored by the NatureMatch API; the phone keeps only the session token.
 * See AccountStore and docs/accounts.md.
 */
class LoginActivity : AppCompatActivity() {

    private lateinit var store: AccountStore
    private val worker: ExecutorService = Executors.newSingleThreadExecutor()
    private var signup = false
    private var busy = false

    private lateinit var title: TextView
    private lateinit var subtitle: TextView
    private lateinit var tabs: ChipGroup
    private lateinit var fieldName: View
    private lateinit var fieldConfirm: View
    private lateinit var layouts: Map<String, TextInputLayout>
    private lateinit var inputs: Map<String, TextInputEditText>
    private lateinit var formError: TextView
    private lateinit var submit: MaterialButton
    private lateinit var switchText: TextView
    private lateinit var switchMode: MaterialButton

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        store = AccountStore(this)
        if (store.current() != null) {
            openHome()
            return
        }
        setContentView(R.layout.activity_login)

        title = findViewById(R.id.login_title)
        subtitle = findViewById(R.id.login_subtitle)
        tabs = findViewById(R.id.tabs)
        fieldName = findViewById(R.id.field_name)
        fieldConfirm = findViewById(R.id.field_confirm)
        layouts = mapOf(
            "name" to findViewById(R.id.name_layout),
            "email" to findViewById(R.id.email_layout),
            "password" to findViewById(R.id.password_layout),
            "confirm" to findViewById(R.id.confirm_layout),
        )
        inputs = mapOf(
            "name" to findViewById(R.id.name),
            "email" to findViewById(R.id.email),
            "password" to findViewById(R.id.password),
            "confirm" to findViewById(R.id.confirm),
        )
        formError = findViewById(R.id.form_error)
        submit = findViewById(R.id.submit)
        switchText = findViewById(R.id.switch_text)
        switchMode = findViewById(R.id.switch_mode)

        signup = savedInstanceState?.getBoolean(K_SIGNUP) ?: false
        tabs.check(if (signup) R.id.tab_signup else R.id.tab_login)
        tabs.setOnCheckedStateChangeListener { _, checked ->
            val wantsSignup = checked.firstOrNull() == R.id.tab_signup
            if (wantsSignup != signup) setMode(wantsSignup)
        }
        switchMode.setOnClickListener { tabs.check(if (signup) R.id.tab_login else R.id.tab_signup) }
        submit.setOnClickListener { submit() }
        inputs.getValue("confirm").setOnEditorActionListener { _, _, _ -> submit(); true }
        // In log-in mode the password is the last field: Enter submits, like the web form.
        inputs.getValue("password").setOnEditorActionListener { _, _, _ ->
            if (signup) false else { submit(); true }
        }
        setMode(signup)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean(K_SIGNUP, signup)
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun setMode(newSignup: Boolean) {
        signup = newSignup
        title.setText(if (signup) R.string.create_account_title else R.string.welcome_back)
        subtitle.setText(if (signup) R.string.signup_subtitle else R.string.login_subtitle)
        fieldName.visibility = if (signup) View.VISIBLE else View.GONE
        fieldConfirm.visibility = if (signup) View.VISIBLE else View.GONE
        layouts.getValue("password").helperText = if (signup) getString(R.string.password_hint) else null
        inputs.getValue("password").imeOptions =
            if (signup) EditorInfo.IME_ACTION_NEXT else EditorInfo.IME_ACTION_DONE
        submit.setText(if (signup) R.string.create_account else R.string.log_in)
        switchText.setText(if (signup) R.string.have_account else R.string.new_here)
        switchMode.setText(if (signup) R.string.log_in else R.string.create_an_account)
        clearErrors()
    }

    private fun clearErrors() {
        layouts.values.forEach { it.error = null }
        formError.visibility = View.GONE
    }

    private fun value(field: String): String = inputs.getValue(field).text?.toString().orEmpty()

    private fun submit() {
        if (busy) return
        clearErrors()
        val name = value("name")
        val email = value("email")
        val password = value("password")
        val confirm = value("confirm")
        val registering = signup

        busy = true
        submit.isEnabled = false
        submit.setText(if (registering) R.string.creating_account else R.string.checking)
        worker.execute {
            val result = try {
                if (registering) store.register(name, email, password, confirm) else store.login(email, password)
            } catch (e: Exception) {
                AuthResult.Error(getString(R.string.login_failed, e.javaClass.simpleName))
            }
            runOnUiThread { finishSubmit(result) }
        }
    }

    private fun finishSubmit(result: AuthResult) {
        if (isFinishing || isDestroyed) return
        busy = false
        submit.isEnabled = true
        submit.setText(if (signup) R.string.create_account else R.string.log_in)
        when (result) {
            is AuthResult.Ok -> openHome()
            is AuthResult.FieldErrors -> {
                var first: View? = null
                for ((field, message) in result.errors) {
                    layouts[field]?.error = message
                    if (first == null) first = inputs[field]
                }
                first?.requestFocus()
            }
            is AuthResult.Error -> {
                inputs.getValue("password").text = null
                formError.text = result.message
                formError.visibility = View.VISIBLE
            }
        }
    }

    private fun openHome() {
        startActivity(Intent(this, HomeActivity::class.java))
        finish()
    }

    companion object {
        private const val K_SIGNUP = "signup"

        /** Sends the visitor to log in and clears the back stack (used when there is no session). */
        fun start(context: Context) {
            context.startActivity(
                Intent(context, LoginActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
            )
        }
    }
}
