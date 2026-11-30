package ai.edulens.glasses

import android.content.SharedPreferences
import java.text.Normalizer

internal class TutorCallName private constructor(val value: String) {
  companion object {
    const val DEFAULT = "EduLens"
    const val KEY = "tutorName"
    private val spaces = Regex("""[\s\p{Z}]+""")
    private val spelling = Regex("""(?=.*\p{L})[\p{L}\p{M}\p{N}]+(?:[ .'’\p{Pd}]+[\p{L}\p{M}\p{N}]+)*\.?""")
    private val wordBreak = Regex("""(?<=\p{Ll})(?=\p{Lu})|[ .'’\p{Pd}]+""")

    fun parse(input: String): TutorCallName? {
      val name = Normalizer.normalize(input, Normalizer.Form.NFC).replace(spaces, " ").trim()
      if (name.length !in 1..40 || !spelling.matches(name)) return null
      return TutorCallName(name)
    }

    fun saved(prefs: SharedPreferences): TutorCallName =
      parse(prefs.getString(KEY, "").orEmpty()) ?: TutorCallName(DEFAULT)
  }

  // Speech recognition can split a compound name, or omit an apostrophe or hyphen.
  private val spoken by lazy {
    wordBreak.split(if (value.equals(DEFAULT, ignoreCase = true)) DEFAULT else value)
      .filter(String::isNotEmpty).joinToString("""[\s\p{Z}.'’\p{Pd}]*""") { Regex.escape(it) }
  }
  private val boundary = """[\s\p{Z},:.!?…\p{Pd}]"""
  private val address by lazy { Regex("""^(?:hey[\s\p{Z},]+)?$spoken(?=$|$boundary)$boundary*""", RegexOption.IGNORE_CASE) }
  private val turnOff by lazy { Regex("""^turn\s+off\s+$spoken[.!?]*$""", RegexOption.IGNORE_CASE) }

  fun addressedQuestion(text: String): String? {
    val transcript = Normalizer.normalize(text, Normalizer.Form.NFC)
    return address.find(transcript)?.let { transcript.substring(it.range.endExclusive) }
  }

  fun isTurnOff(text: String): Boolean = turnOff.matches(Normalizer.normalize(text, Normalizer.Form.NFC))
}
