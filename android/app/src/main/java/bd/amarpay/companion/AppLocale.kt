package bd.amarpay.companion

import android.content.Context
import android.content.res.Configuration
import android.os.LocaleList
import java.util.Locale

/** Stores and applies the Bangla/English UI language on every activity context. */
object AppLocale {
    const val BANGLA = "bn"
    const val ENGLISH = "en"

    private const val PREFS = "amarpay_locale"
    private const val KEY = "language"

    fun current(context: Context): String {
        val stored = context.applicationContext
            .getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY, BANGLA)
        return if (stored == ENGLISH) ENGLISH else BANGLA
    }

    fun set(context: Context, language: String) {
        val normalized = if (language == ENGLISH) ENGLISH else BANGLA
        context.applicationContext
            .getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(KEY, normalized)
            .apply()
    }

    fun toggle(context: Context): String {
        val next = if (current(context) == BANGLA) ENGLISH else BANGLA
        set(context, next)
        return next
    }

    fun wrap(context: Context): Context {
        val language = current(context)
        val locale = if (language == BANGLA) Locale("bn", "BD") else Locale.ENGLISH
        Locale.setDefault(locale)
        val configuration = Configuration(context.resources.configuration)
        configuration.setLocales(LocaleList(locale))
        configuration.setLayoutDirection(locale)
        return context.createConfigurationContext(configuration)
    }
}
