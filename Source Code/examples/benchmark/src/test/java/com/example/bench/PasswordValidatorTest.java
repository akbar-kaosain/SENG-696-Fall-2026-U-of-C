package com.example.bench;

import static org.junit.Assert.*;

import java.util.Arrays;
import java.util.Collections;
import org.junit.Test;

public class PasswordValidatorTest {
    private final PasswordValidator v = new PasswordValidator();

    @Test
    public void validPasswordHasNoProblems() {
        assertEquals(Collections.emptyList(), v.validate("Abcdef1!"));
    }

    @Test
    public void nullPassword() {
        assertEquals(Arrays.asList("password is required"), v.validate(null));
    }

    @Test
    public void problemsAreReportedInOrder() {
        assertEquals(Arrays.asList("too short", "needs an uppercase letter", "needs a digit",
                "needs a special character"), v.validate("abc"));
    }

    @Test
    public void spacesAndRepeats() {
        assertEquals(Arrays.asList("must not contain spaces"), v.validate("Abc def1!x"));
        assertEquals(Arrays.asList("must not repeat a character 3 times"), v.validate("Aaaa1!xyz"));
    }

    @Test
    public void tooLong() {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < 17; i++) {
            sb.append("Aa1!");
        }
        assertEquals(Arrays.asList("too long"), v.validate(sb.toString()));
    }

    @Test
    public void strengthScore() {
        assertEquals(0, v.strength(null));
        assertEquals(0, v.strength(""));
        assertEquals(0, v.strength("abc"));
        assertEquals(1, v.strength("abcdefgh"));
        assertEquals(2, v.strength("Abcdefgh1"));
        assertEquals(2, v.strength("abcdefgh!"));
        assertEquals(4, v.strength("Abcdefgh1234!"));
    }
}
