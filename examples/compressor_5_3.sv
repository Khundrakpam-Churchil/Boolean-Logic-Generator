`timescale 1ns/1ps

module compressor_5_3 (
    input  logic x4,
    input  logic x3,
    input  logic x2,
    input  logic x1,
    input  logic x0,
    output logic sum_a,
    output logic c1_a,
    output logic c2_a
);

    assign sum_a = (x0 & x1 & x2 & x3 & x4) | (x0 & x1 & x2 & ~x3 & ~x4) | (x0 & x1 & x3 & ~x2 & ~x4) | (x0 & x1 & x4 & ~x2 & ~x3) | (x0 & x2 & x3 & ~x1 & ~x4) | (x0 & x2 & x4 & ~x1 & ~x3) | (x0 & x3 & x4 & ~x1 & ~x2) | (x1 & x2 & x3 & ~x0 & ~x4) | (x1 & x2 & x4 & ~x0 & ~x3) | (x1 & x3 & x4 & ~x0 & ~x2) | (x2 & x3 & x4 & ~x0 & ~x1) | (x0 & ~x1 & ~x2 & ~x3 & ~x4) | (x1 & ~x0 & ~x2 & ~x3 & ~x4) | (x2 & ~x0 & ~x1 & ~x3 & ~x4) | (x3 & ~x0 & ~x1 & ~x2 & ~x4) | (x4 & ~x0 & ~x1 & ~x2 & ~x3);
    assign c1_a = (x0 & x1 & ~x4) | (x0 & x2 & ~x4) | (x1 & x2 & ~x4) | (x4 & ~x0 & ~x1) | (x4 & ~x0 & ~x2) | (x4 & ~x1 & ~x2);
    assign c2_a = (x0 & x1 & x4) | (x0 & x2 & x4) | (x1 & x2 & x4);

endmodule
