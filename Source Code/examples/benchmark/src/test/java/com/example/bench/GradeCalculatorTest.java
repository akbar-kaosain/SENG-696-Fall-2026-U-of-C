package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class GradeCalculatorTest {
    private final GradeCalculator g = new GradeCalculator();

    @Test
    public void letterGradeBands() {
        assertEquals("A", g.letterGrade(95, false, 0));
        assertEquals("B", g.letterGrade(88, false, 2));
        assertEquals("D", g.letterGrade(72, false, 3));
        assertEquals("F", g.letterGrade(59.9, false, 0));
    }

    @Test
    public void extraCreditAndLatePenalties() {
        assertEquals("A", g.letterGrade(85, true, 0));
        assertEquals("D", g.letterGrade(75, false, 5));
        assertEquals("B", g.letterGrade(79.5, true, 1));
    }

    @Test
    public void scoreIsClamped() {
        assertEquals("A", g.letterGrade(102, false, 0));
        assertEquals("F", g.letterGrade(5, false, 10));
    }

    @Test
    public void gpaAverages() {
        assertEquals(3.0, g.gpa(new String[] {"A", "B", "C"}), 1e-9);
        assertEquals(2.0, g.gpa(new String[] {"A", "F"}), 1e-9);
        assertEquals(3.33, g.gpa(new String[] {"A", "B", "B"}), 1e-9);
        assertEquals(0.0, g.gpa(new String[] {}), 1e-9);
        assertEquals(0.0, g.gpa(null), 1e-9);
    }

    @Test(expected = IllegalArgumentException.class)
    public void gpaRejectsUnknownGrade() {
        g.gpa(new String[] {"A", "E"});
    }
}
