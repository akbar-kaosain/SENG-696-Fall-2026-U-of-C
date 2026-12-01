package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class RiskAssessorTest {
    private final RiskAssessor r = new RiskAssessor();

    @Test
    public void decisions() {
        assertEquals("APPROVED", r.assess(new Applicant(800, 100000, 1000, 6, true)));
        assertEquals("REVIEW", r.assess(new Applicant(700, 60000, 1500, 3, false)));
        assertEquals("REJECTED", r.assess(new Applicant(600, 40000, 1800, 1, false)));
        assertEquals("REVIEW", r.assess(new Applicant(690, 50000, 1000, 1, true)));
    }

    @Test
    public void edgeCases() {
        assertEquals("REVIEW", r.assess(new Applicant(760, 0, 0, 10, false)));
        assertEquals("APPROVED", r.assess(new Applicant(580, 80000, 500, 5, true)));
    }

    @Test(expected = IllegalArgumentException.class)
    public void creditScoreTooHigh() {
        r.assess(new Applicant(900, 50000, 100, 1, false));
    }

    @Test(expected = IllegalArgumentException.class)
    public void creditScoreTooLow() {
        r.assess(new Applicant(250, 50000, 100, 1, false));
    }
}
