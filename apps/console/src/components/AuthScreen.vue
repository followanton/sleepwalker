<template>
  <div class="auth-screen">
    <div class="auth-container">
      <!-- Logo -->
      <div class="auth-logo">
        <img :src="logoSrc" alt="Sleepwalker" class="logo-img" />
      </div>

      <!-- Confirmation Pending Screen with OTP -->
      <div v-if="confirmationPending" class="auth-card confirmation-card">
        <div class="confirmation-icon">✉️</div>
        <h2 class="confirmation-title">Verify your email</h2>
        <p class="confirmation-text">
          We sent a verification code to:<br />
          <strong>{{ pendingEmail }}</strong>
        </p>
        <form @submit.prevent="handleConfirmOtp" class="otp-form">
          <div class="otp-input-container">
            <input
              v-model="confirmOtpCode"
              type="text"
              inputmode="numeric"
              maxlength="8"
              placeholder="Enter the code from the email"
              class="otp-input"
              autocomplete="one-time-code"
            />
          </div>
          <div v-if="otpError" class="error otp-error">{{ otpError }}</div>
          <button type="submit" class="submit-btn" :disabled="otpLoading || confirmOtpCode.length < 6">
            <span v-if="otpLoading">Verifying...</span>
            <span v-else>Verify email</span>
          </button>
        </form>
        <div class="confirmation-actions">
          <button
            class="resend-btn-secondary"
            :disabled="resendLoading || resendCooldown > 0"
            @click="handleResend"
          >
            <span v-if="resendLoading">Sending...</span>
            <span v-else-if="resendCooldown > 0">Resend in {{ resendCooldown }}s</span>
            <span v-else>Resend code</span>
          </button>
          <button class="back-btn-link" @click="resetToSignup">
            Use different email
          </button>
        </div>
        <p class="confirmation-spam">
          Check your spam folder if you don't see it within a few minutes.
        </p>
      </div>

      <!-- Forgot Password Screen -->
      <div v-else-if="showForgotPassword" class="auth-card confirmation-card">
        <!-- Step 1: Enter email -->
        <template v-if="!resetEmailSent">
          <h2 class="confirmation-title">Reset password</h2>
          <p class="confirmation-text">
            Enter your email and we'll send you a code to reset your password.
          </p>
          <form @submit.prevent="handleForgotPassword" class="auth-form" style="margin-top: 20px;">
            <div class="form-group">
              <label for="reset-email">Email</label>
              <input
                id="reset-email"
                v-model="resetEmail"
                type="email"
                placeholder="you@example.com"
                required
                autocomplete="email"
              />
            </div>
            <div v-if="error" class="error">{{ error }}</div>
            <button type="submit" class="submit-btn" :disabled="resetLoading">
              <span v-if="resetLoading">Sending...</span>
              <span v-else>Send reset code</span>
            </button>
            <button type="button" class="back-btn" @click="showForgotPassword = false">
              Back to login
            </button>
          </form>
        </template>
        <!-- Step 2: Enter OTP code -->
        <template v-else-if="!recoveryOtpVerified">
          <div class="confirmation-icon">✉️</div>
          <h2 class="confirmation-title">Enter verification code</h2>
          <p class="confirmation-text">
            We sent a verification code to:<br />
            <strong>{{ resetEmail }}</strong>
          </p>
          <form @submit.prevent="handleVerifyRecoveryOtp" class="otp-form">
            <div class="otp-input-container">
              <input
                v-model="recoveryOtpCode"
                type="text"
                inputmode="numeric"
                maxlength="8"
                placeholder="Enter the code from the email"
                class="otp-input"
                autocomplete="one-time-code"
              />
            </div>
            <div v-if="otpError" class="error otp-error">{{ otpError }}</div>
            <button type="submit" class="submit-btn" :disabled="otpLoading || recoveryOtpCode.length < 6">
              <span v-if="otpLoading">Verifying...</span>
              <span v-else>Verify code</span>
            </button>
          </form>
          <div class="confirmation-actions">
            <button
              class="resend-btn-secondary"
              :disabled="resetLoading || resendCooldown > 0"
              @click="handleResendRecovery"
            >
              <span v-if="resetLoading">Sending...</span>
              <span v-else-if="resendCooldown > 0">Resend in {{ resendCooldown }}s</span>
              <span v-else>Resend code</span>
            </button>
            <button class="back-btn-link" @click="backToLogin">
              Back to login
            </button>
          </div>
          <p class="confirmation-spam">
            Check your spam folder if you don't see it within a few minutes.
          </p>
        </template>
        <!-- Step 3: Set new password -->
        <template v-else>
          <h2 class="confirmation-title">Set new password</h2>
          <p class="confirmation-text">
            Enter your new password below.
          </p>
          <form @submit.prevent="handleSetNewPassword" class="auth-form" style="margin-top: 20px;">
            <div class="form-group">
              <label for="new-password">New password</label>
              <div class="password-input">
                <input
                  id="new-password"
                  v-model="newPasswordValue"
                  :type="showNewPasswordField ? 'text' : 'password'"
                  placeholder="••••••••"
                  required
                  :minlength="MIN_PASSWORD_LENGTH"
                  autocomplete="new-password"
                />
                <button
                  type="button"
                  class="password-toggle"
                  :aria-label="showNewPasswordField ? 'Hide password' : 'Show password'"
                  @click="showNewPasswordField = !showNewPasswordField"
                  tabindex="-1"
                >
                  <EyeOff v-if="showNewPasswordField" :size="16" />
                  <Eye v-else :size="16" />
                </button>
              </div>
            </div>
            <div class="form-group">
              <label for="confirm-password">Confirm password</label>
              <div class="password-input">
                <input
                  id="confirm-password"
                  v-model="confirmPasswordValue"
                  :type="showConfirmPasswordField ? 'text' : 'password'"
                  placeholder="••••••••"
                  required
                  :minlength="MIN_PASSWORD_LENGTH"
                  autocomplete="new-password"
                />
                <button
                  type="button"
                  class="password-toggle"
                  :aria-label="showConfirmPasswordField ? 'Hide password' : 'Show password'"
                  @click="showConfirmPasswordField = !showConfirmPasswordField"
                  tabindex="-1"
                >
                  <EyeOff v-if="showConfirmPasswordField" :size="16" />
                  <Eye v-else :size="16" />
                </button>
              </div>
            </div>
            <div v-if="passwordError" class="error">{{ passwordError }}</div>
            <button type="submit" class="submit-btn" :disabled="passwordLoading">
              <span v-if="passwordLoading">Updating...</span>
              <span v-else>Update password</span>
            </button>
          </form>
        </template>
      </div>

      <!-- Auth Form -->
      <div v-else class="auth-card">
        <div class="auth-tabs">
          <button
            :class="['tab', mode === 'login' ? 'active' : '']"
            @click="mode = 'login'"
          >
            Log in
          </button>
          <button
            :class="['tab', mode === 'signup' ? 'active' : '']"
            @click="mode = 'signup'"
          >
            Sign up
          </button>
        </div>

        <form @submit.prevent="handleSubmit" class="auth-form">
          <div class="form-group">
            <label for="email">Email</label>
            <input
              id="email"
              v-model="email"
              type="email"
              placeholder="you@example.com"
              required
              autocomplete="email"
            />
          </div>

          <div class="form-group">
            <label for="password">Password</label>
            <div class="password-input">
              <input
                id="password"
                v-model="password"
                :type="showPassword ? 'text' : 'password'"
                placeholder="••••••••"
                required
                :minlength="mode === 'signup' ? MIN_PASSWORD_LENGTH : undefined"
                :autocomplete="mode === 'signup' ? 'new-password' : 'current-password'"
              />
              <button
                type="button"
                class="password-toggle"
                :aria-label="showPassword ? 'Hide password' : 'Show password'"
                :aria-pressed="showPassword"
                @click="showPassword = !showPassword"
                tabindex="-1"
              >
                <EyeOff v-if="showPassword" :size="16" />
                <Eye v-else :size="16" />
              </button>
            </div>
            <span v-if="mode === 'signup'" class="password-hint">Minimum {{ MIN_PASSWORD_LENGTH }} characters</span>
            <button
              v-if="mode === 'login'"
              type="button"
              class="forgot-password-link"
              @click="openForgotPassword"
            >
              Forgot password?
            </button>
          </div>

          <!--
            Existing-account notice (signup only). Supabase signUp() does not
            return an error when the email already belongs to a confirmed
            account (email-enumeration protection). It returns a user object
            with an empty `identities` array instead (see handleSubmit()).
            We surface that as an actionable hint rather than a silent
            "check your email" dead end.
          -->
          <div v-if="existingAccountEmail" class="notice">
            <p class="notice-text">
              An account with <strong>{{ existingAccountEmail }}</strong> already exists.
              Log in or reset your password instead.
            </p>
            <div class="notice-actions">
              <button type="button" class="notice-primary" @click="switchToLoginPrefilled">
                Log in
              </button>
              <button type="button" class="notice-secondary" @click="openForgotPasswordPrefilled">
                Reset password
              </button>
            </div>
          </div>

          <div v-if="error" class="error">{{ error }}</div>

          <button
            type="submit"
            :class="['submit-btn', mode === 'login' ? 'submit-btn-login' : 'submit-btn-signup']"
            :disabled="loading"
          >
            <span v-if="loading">{{ mode === 'login' ? 'Logging in...' : 'Signing up...' }}</span>
            <span v-else>{{ mode === 'login' ? 'Log in' : 'Sign up' }}</span>
          </button>
        </form>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, watch } from 'vue'
import { Eye, EyeOff } from 'lucide-vue-next'
import { MIN_PASSWORD_LENGTH, supabaseAuth } from '@/lib/supabase'

const props = defineProps<{
  authError?: string | null
}>()

const emit = defineEmits<{
  (e: 'authenticated'): void
}>()

// Detect theme for logo
const isDarkMode = ref(true)
onMounted(() => {
  const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
  const savedTheme = localStorage.getItem('sleepwalker-theme')
  isDarkMode.value = savedTheme ? savedTheme === 'dark' : prefersDark

  // Show auth error from URL hash (e.g., expired recovery flow)
  if (props.authError) {
    error.value = props.authError
  }
})

const logoSrc = computed(() =>
  isDarkMode.value
    ? '/brand/sw_new_full_white.svg'
    : '/brand/sw_new_full_black.svg'
)

const mode = ref<'login' | 'signup'>('login')
const email = ref('')
const password = ref('')
const showPassword = ref(false)
const loading = ref(false)
const error = ref('')

// Confirmation pending state
const confirmationPending = ref(false)
const pendingEmail = ref('')
const resendLoading = ref(false)
const resendCooldown = ref(0)

// Forgot password state
const showForgotPassword = ref(false)
const resetEmail = ref('')
const resetLoading = ref(false)
const resetEmailSent = ref(false)

// OTP verification state (for signup confirmation)
const confirmOtpCode = ref('')
const otpLoading = ref(false)
const otpError = ref('')

// Password recovery OTP state
const recoveryOtpCode = ref('')
const recoveryOtpVerified = ref(false)
const newPasswordValue = ref('')
const confirmPasswordValue = ref('')
const showNewPasswordField = ref(false)
const showConfirmPasswordField = ref(false)
const passwordLoading = ref(false)
const passwordError = ref('')

// Existing-account detection (signup with already-registered email).
// Holds the email when Supabase silently suppresses a duplicate signup so
// the template can render an actionable notice. Cleared when the user
// changes the email field or switches tabs (see watchers below).
const existingAccountEmail = ref<string | null>(null)

// Supabase reports a failing sign-up trigger, such as the optional disposable
// email domain check, as a generic database error.
const SIGNUP_DATABASE_ERROR = 'Could not create the account. Temporary email providers are not accepted, so use a long-term address. If this keeps happening, check the Supabase logs.'

watch(email, () => {
  if (existingAccountEmail.value) existingAccountEmail.value = null
})
watch(mode, () => {
  if (existingAccountEmail.value) existingAccountEmail.value = null
})

function switchToLoginPrefilled() {
  // Email is already in `email` ref from the signup form; keep it.
  // Clear the password since the signup password is unlikely to match
  // the existing account's password.
  password.value = ''
  error.value = ''
  existingAccountEmail.value = null
  mode.value = 'login'
}

function openForgotPasswordPrefilled() {
  resetEmail.value = existingAccountEmail.value || email.value
  existingAccountEmail.value = null
  error.value = ''
  showForgotPassword.value = true
}

function resetToSignup() {
  confirmationPending.value = false
  pendingEmail.value = ''
  email.value = ''
  password.value = ''
  error.value = ''
  confirmOtpCode.value = ''
  otpError.value = ''
  mode.value = 'signup'
}

function backToLogin() {
  showForgotPassword.value = false
  resetEmail.value = ''
  resetEmailSent.value = false
  recoveryOtpCode.value = ''
  recoveryOtpVerified.value = false
  newPasswordValue.value = ''
  confirmPasswordValue.value = ''
  otpError.value = ''
  passwordError.value = ''
  error.value = ''
}

function openForgotPassword() {
  error.value = ''
  resetEmail.value = email.value
  showForgotPassword.value = true
}

async function handleForgotPassword() {
  if (resetLoading.value) return

  resetLoading.value = true
  error.value = ''

  try {
    const { error: resetError } = await supabaseAuth.auth.resetPasswordForEmail(
      resetEmail.value,
      { redirectTo: `${window.location.origin}?purpose=recovery` }
    )

    if (resetError) {
      error.value = resetError.message
    } else {
      resetEmailSent.value = true
    }
  } catch (e) {
    error.value = 'Failed to send reset email'
    console.error(e)
  } finally {
    resetLoading.value = false
  }
}

async function handleResend() {
  if (resendCooldown.value > 0 || resendLoading.value) return

  resendLoading.value = true
  error.value = ''

  try {
    const { error: resendError } = await supabaseAuth.auth.resend({
      type: 'signup',
      email: pendingEmail.value,
      options: {
        emailRedirectTo: `${window.location.origin}?purpose=signup`,
      },
    })

    if (resendError) {
      error.value = resendError.message
    } else {
      // Start cooldown
      resendCooldown.value = 60
      const interval = setInterval(() => {
        resendCooldown.value--
        if (resendCooldown.value <= 0) {
          clearInterval(interval)
        }
      }, 1000)
    }
  } catch (e) {
    error.value = 'Failed to resend email'
    console.error(e)
  } finally {
    resendLoading.value = false
  }
}

// Handle signup confirmation OTP verification
async function handleConfirmOtp() {
  if (otpLoading.value || confirmOtpCode.value.length < 6) return

  otpLoading.value = true
  otpError.value = ''

  try {
    // Use 'email' type - 'signup' is deprecated in newer Supabase versions
    const { error: verifyError } = await supabaseAuth.auth.verifyOtp({
      email: pendingEmail.value,
      token: confirmOtpCode.value,
      type: 'email',
    })

    if (verifyError) {
      otpError.value = verifyError.message
    } else {
      // Success - user is now signed in
      emit('authenticated')
    }
  } catch (e) {
    otpError.value = 'Failed to verify code'
    console.error(e)
  } finally {
    otpLoading.value = false
  }
}

// Handle password recovery OTP verification
async function handleVerifyRecoveryOtp() {
  if (otpLoading.value || recoveryOtpCode.value.length < 6) return

  otpLoading.value = true
  otpError.value = ''

  try {
    const { error: verifyError } = await supabaseAuth.auth.verifyOtp({
      email: resetEmail.value,
      token: recoveryOtpCode.value,
      type: 'recovery',
    })

    if (verifyError) {
      otpError.value = verifyError.message
    } else {
      // OTP verified - show password form
      recoveryOtpVerified.value = true
    }
  } catch (e) {
    otpError.value = 'Failed to verify code'
    console.error(e)
  } finally {
    otpLoading.value = false
  }
}

// Handle resending recovery code
async function handleResendRecovery() {
  if (resetLoading.value || resendCooldown.value > 0) return

  resetLoading.value = true
  otpError.value = ''

  try {
    const { error: resetError } = await supabaseAuth.auth.resetPasswordForEmail(
      resetEmail.value,
      { redirectTo: `${window.location.origin}?purpose=recovery` }
    )

    if (resetError) {
      otpError.value = resetError.message
    } else {
      // Start cooldown
      resendCooldown.value = 60
      const interval = setInterval(() => {
        resendCooldown.value--
        if (resendCooldown.value <= 0) {
          clearInterval(interval)
        }
      }, 1000)
    }
  } catch (e) {
    otpError.value = 'Failed to resend code'
    console.error(e)
  } finally {
    resetLoading.value = false
  }
}

// Handle setting new password after OTP verification
async function handleSetNewPassword() {
  if (passwordLoading.value) return

  passwordError.value = ''

  if (newPasswordValue.value !== confirmPasswordValue.value) {
    passwordError.value = 'Passwords do not match'
    return
  }

  if (newPasswordValue.value.length < MIN_PASSWORD_LENGTH) {
    passwordError.value = `Password must be at least ${MIN_PASSWORD_LENGTH} characters`
    return
  }

  passwordLoading.value = true

  try {
    const { error: updateError } = await supabaseAuth.auth.updateUser({
      password: newPasswordValue.value
    })

    if (updateError) {
      passwordError.value = updateError.message
    } else {
      // Success - user is now signed in with new password
      emit('authenticated')
    }
  } catch (e) {
    passwordError.value = 'Failed to update password'
    console.error(e)
  } finally {
    passwordLoading.value = false
  }
}

async function handleSubmit() {
  error.value = ''
  loading.value = true

  try {
    if (mode.value === 'signup') {
      const { data, error: signUpError } = await supabaseAuth.auth.signUp({
        email: email.value,
        password: password.value,
        options: {
          emailRedirectTo: `${window.location.origin}?purpose=signup`,
        }
      })

      if (signUpError) {
        error.value = signUpError.message.includes('Database error saving new user')
          ? SIGNUP_DATABASE_ERROR
          : signUpError.message
      } else if (data.user && data.user.identities && data.user.identities.length === 0) {
        // Supabase email-enumeration protection: when the email already
        // belongs to a *confirmed* account, signUp() returns success with
        // an empty identities array instead of erroring. Surface this so
        // the user can log in or reset their password rather than waiting
        // for a confirmation email that will never arrive.
        // Note: unconfirmed-existing accounts still get the standard
        // "check your email" flow because Supabase resends the
        // confirmation in that case (identities is non-empty).
        existingAccountEmail.value = email.value
      } else if (data.session) {
        // Email confirmation is off on this instance: the user is signed in.
        emit('authenticated')
      } else {
        // Show confirmation pending screen
        pendingEmail.value = email.value
        confirmationPending.value = true
      }
    } else {
      const { error: signInError } = await supabaseAuth.auth.signInWithPassword({
        email: email.value,
        password: password.value
      })

      if (signInError) {
        // Handle unconfirmed email error
        if (signInError.message.includes('Email not confirmed')) {
          error.value = 'Please confirm your email address first. Check your inbox for the verification code.'
        } else {
          error.value = signInError.message
        }
      } else {
        emit('authenticated')
      }
    }
  } catch (e) {
    error.value = 'An unexpected error occurred'
    console.error(e)
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.auth-screen {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background:
    radial-gradient(circle at 50% 0%, var(--surface-8) 0%, transparent 42%),
    var(--bg-primary);
}

.auth-container {
  width: 100%;
  max-width: 400px;
}

.auth-logo {
  text-align: center;
  margin-bottom: 32px;
  filter: drop-shadow(0 10px 24px var(--shadow-color));
}

.logo-img {
  height: 32px;
  width: auto;
}

.auth-card {
  background:
    linear-gradient(180deg, var(--surface-4) 0%, transparent 100%),
    var(--bg-secondary);
  border: 1px solid var(--surface-12);
  border-radius: 18px;
  padding: 24px;
  min-height: 460px;
  box-sizing: border-box;
  box-shadow: 0 24px 70px var(--shadow-color), inset 0 1px 0 var(--surface-8);
}

.auth-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 24px;
}

.tab {
  flex: 1;
  padding: 12px;
  min-height: 44px;
  border: 1px solid var(--surface-8);
  background: var(--interactive-surface);
  color: var(--text-secondary);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border-radius: 10px;
  transition: background-color 0.2s ease, border-color 0.2s ease, color 0.2s ease, transform 0.12s ease;
}

.tab:hover {
  background: var(--interactive-hover);
  border-color: var(--surface-18);
  color: var(--text-primary);
}

.tab.active {
  border-color: var(--text-primary);
  background: var(--interactive-selected);
  color: var(--text-primary);
  box-shadow: inset 0 1px 0 var(--surface-8);
}

.auth-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.form-group label {
  font-size: 14px;
  color: var(--text-secondary);
  font-weight: 500;
}

.form-group input[type="email"],
.form-group input[type="password"],
.form-group input[type="text"] {
  padding: 13px 16px;
  background-color: var(--surface-4);
  border: 1px solid var(--surface-12);
  border-radius: 10px;
  color: var(--text-primary);
  font-size: 14px;
  transition: border-color 0.2s, background-color 0.2s, box-shadow 0.2s;
  width: 100%;
  box-sizing: border-box;
}

.form-group input::placeholder {
  color: var(--text-muted);
}

.form-group input:focus {
  outline: none;
  border-color: var(--text-primary);
  background-color: var(--surface-6);
  box-shadow: 0 0 0 3px var(--surface-8);
}

.password-input {
  position: relative;
}

.password-input input {
  padding-right: 40px;
}

.password-toggle {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  background: none;
  border: none;
  padding: 4px;
  color: var(--text-muted);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 4px;
}

.password-toggle:hover {
  color: var(--text-primary);
  background: var(--hover);
}

.password-toggle:focus-visible {
  outline: 2px solid var(--bg-tertiary);
  outline-offset: 1px;
}

.password-hint {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 4px;
}

.forgot-password-link {
  background: none;
  border: 1px solid transparent;
  padding: 4px 6px;
  margin-top: 6px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
  text-align: left;
  border-radius: 6px;
  transition: color 0.2s, background-color 0.2s, border-color 0.2s;
}

.forgot-password-link:hover {
  color: var(--text-primary);
  background-color: var(--surface-5);
  border-color: var(--surface-8);
}

.error {
  background-color: rgba(239, 68, 68, 0.12);
  color: var(--error);
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid rgba(239, 68, 68, 0.32);
  font-size: 14px;
}

/* Sibling of .error: same shape, neutral tone. Used for informational
   states (e.g. "this email already has an account") that are not failures
   from the user's perspective and should not signal alarm. */
.notice {
  background-color: var(--surface-4);
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid var(--surface-12);
  font-size: 14px;
}

.notice-text {
  margin: 0 0 12px 0;
  color: var(--text-secondary);
  line-height: 1.45;
}

.notice-text strong {
  color: var(--text-primary);
}

.notice-actions {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.notice-primary,
.notice-secondary {
  padding: 10px 12px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.2s, border-color 0.2s;
}

.notice-primary {
  background-color: var(--text-primary);
  color: var(--bg-primary);
  border: none;
}

.notice-primary:hover {
  opacity: 0.9;
}

.notice-secondary {
  background-color: transparent;
  color: var(--text-secondary);
  border: 1px solid var(--border);
}

.notice-secondary:hover {
  background-color: var(--surface-5);
  border-color: var(--surface-18);
  color: var(--text-primary);
}

.submit-btn {
  padding: 13px 14px;
  background-color: var(--text-primary);
  color: var(--bg-primary);
  border: none;
  border-radius: 10px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 10px 28px var(--shadow-color), inset 0 1px 0 rgba(255, 255, 255, 0.16);
  transition: opacity 0.15s ease, box-shadow 0.15s ease, transform 0.1s ease;
}

.submit-btn:hover:not(:disabled) {
  opacity: 0.92;
  box-shadow: 0 14px 34px var(--shadow-color), inset 0 1px 0 rgba(255, 255, 255, 0.18);
}

/* Mode-coloured CTA states. Login = AC green (#22c55e), Sign up = CI
   purple (#a78bfa). Tinted background only: text stays at the default
   --text-primary so contrast is preserved across both themes and the
   colour reveal lives in the surface, not the label. Press adds a
   deeper tint plus a tactile scale. */
.submit-btn-login:hover:not(:disabled) {
  box-shadow: 0 14px 34px rgba(34, 197, 94, 0.18), inset 0 1px 0 rgba(255, 255, 255, 0.18);
}

.submit-btn-login:active:not(:disabled) {
  transform: scale(0.98);
}

.submit-btn-signup:hover:not(:disabled) {
  box-shadow: 0 14px 34px rgba(167, 139, 250, 0.20), inset 0 1px 0 rgba(255, 255, 255, 0.18);
}

.submit-btn-signup:active:not(:disabled) {
  transform: scale(0.98);
}

.submit-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* Confirmation pending screen */
.confirmation-card {
  text-align: center;
  padding: 32px 24px;
}

.confirmation-icon {
  font-size: 48px;
  margin-bottom: 16px;
}

.confirmation-title {
  font-size: 22px;
  font-weight: 600;
  color: var(--text-primary);
  margin: 0 0 12px 0;
}

.confirmation-text {
  font-size: 15px;
  color: var(--text-secondary);
  margin: 0 0 8px 0;
  line-height: 1.5;
}

.confirmation-text strong {
  color: var(--text-primary);
}

.confirmation-hint {
  font-size: 14px;
  color: var(--text-muted);
  margin: 0 0 24px 0;
}

.confirmation-actions {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 20px;
}

.resend-btn {
  padding: 12px;
  background-color: var(--bg-tertiary);
  color: var(--text-primary);
  border: none;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.2s;
}

.resend-btn:hover:not(:disabled) {
  background-color: var(--purple-hover);
}

.resend-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.back-btn {
  padding: 12px;
  background-color: transparent;
  color: var(--text-secondary);
  border: 1px solid var(--surface-12);
  border-radius: 10px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.2s, border-color 0.2s, color 0.2s;
}

.back-btn:hover {
  background-color: var(--surface-5);
  border-color: var(--surface-18);
  color: var(--text-primary);
}

.confirmation-spam {
  font-size: 13px;
  color: var(--text-muted);
  margin: 0;
}

/* OTP Input Styles */
.otp-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin: 20px 0;
}

.otp-input-container {
  display: flex;
  justify-content: center;
}

.otp-input {
  width: 100%;
  max-width: 240px;
  padding: 16px 20px;
  background-color: var(--surface-4);
  border: 2px solid var(--surface-12);
  border-radius: 14px;
  color: var(--text-primary);
  font-family: 'SF Mono', Monaco, 'Courier New', monospace;
  font-size: 24px;
  font-weight: 600;
  text-align: center;
  letter-spacing: 4px;
  box-shadow: inset 0 1px 0 var(--surface-8);
  transition: border-color 0.2s, background-color 0.2s, box-shadow 0.2s;
}

.otp-input::placeholder {
  font-size: 14px;
  letter-spacing: normal;
  color: var(--text-muted);
}

.otp-input:focus {
  outline: none;
  border-color: var(--text-primary);
  background-color: var(--surface-6);
  box-shadow: 0 0 0 4px var(--surface-8), inset 0 1px 0 var(--surface-12);
}

.otp-error {
  text-align: center;
}

.resend-btn-secondary {
  background: transparent;
  border: 1px solid transparent;
  padding: 8px;
  font-size: 14px;
  color: var(--text-secondary);
  cursor: pointer;
  border-radius: 8px;
  transition: color 0.2s, background-color 0.2s, border-color 0.2s;
}

.resend-btn-secondary:hover:not(:disabled) {
  color: var(--text-primary);
  background-color: var(--surface-5);
  border-color: var(--surface-8);
}

.resend-btn-secondary:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.back-btn-link {
  background: transparent;
  border: 1px solid transparent;
  padding: 8px;
  font-size: 13px;
  color: var(--text-muted);
  cursor: pointer;
  border-radius: 8px;
  transition: color 0.2s, background-color 0.2s, border-color 0.2s;
}

.back-btn-link:hover {
  color: var(--text-primary);
  background-color: var(--surface-4);
  border-color: var(--surface-8);
}
</style>
