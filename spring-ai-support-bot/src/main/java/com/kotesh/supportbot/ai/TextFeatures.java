package com.kotesh.supportbot.ai;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/** Tokenising shared by the offline models: lower case, stop words dropped, light stemming. */
public final class TextFeatures {

    private static final Pattern NON_WORD = Pattern.compile("[^a-z0-9]+");

    static final Set<String> STOP_WORDS = Set.of(
            "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "do", "does", "did",
            "for", "from", "get", "has", "have", "how", "i", "if", "in", "into", "is", "it", "its",
            "me", "my", "of", "on", "or", "our", "please", "should", "so", "some", "than", "that",
            "the", "their", "them", "then", "there", "these", "they", "this", "to", "was", "we",
            "what", "when", "where", "which", "who", "why", "will", "with", "would", "you", "your",
            "any", "about", "also", "way", "want", "need", "s", "t");

    private TextFeatures() {
    }

    /** Content terms of {@code text}, stemmed, in order, duplicates kept. */
    public static List<String> terms(String text) {
        var terms = new ArrayList<String>();
        for (String token : NON_WORD.split(text.toLowerCase(Locale.ROOT))) {
            if (token.isEmpty() || STOP_WORDS.contains(token)) {
                continue;
            }
            terms.add(stem(token));
        }
        return terms;
    }

    /** A few suffix rules, enough to join "tasks"/"task", "deleting"/"delete", "ordered"/"order". */
    static String stem(String word) {
        if (word.length() <= 2 || Character.isDigit(word.charAt(0))) {
            return word;
        }
        if (word.endsWith("ies") && word.length() > 4) {
            return word.substring(0, word.length() - 3) + "y";
        }
        if (word.endsWith("ing") && word.length() > 4) {
            return trimE(word.substring(0, word.length() - 3));
        }
        if (word.endsWith("ed") && word.length() > 4) {
            return trimE(word.substring(0, word.length() - 2));
        }
        if (word.endsWith("es") && word.length() > 4 && "sxz".indexOf(word.charAt(word.length() - 3)) >= 0) {
            return word.substring(0, word.length() - 2);
        }
        if (word.endsWith("s") && !word.endsWith("ss") && !word.endsWith("us")) {
            return trimE(word.substring(0, word.length() - 1));
        }
        return trimE(word);
    }

    /** Drops a final "e" so "delete", "deleted" and "deleting" meet at "delet". */
    private static String trimE(String stem) {
        return stem.length() > 2 && stem.endsWith("e") ? stem.substring(0, stem.length() - 1) : stem;
    }
}
